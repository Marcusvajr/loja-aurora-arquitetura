"""SAGA orquestrada do fechamento de pedido.

Passos:            reservar estoque  ->  autorizar pagamento  ->  confirmar (+ outbox PedidoConfirmado.v1)
Compensações:      liberar estoque   <-  (pagamento recusado ou indisponível)
Se a compensação também falhar, o pedido vai para requer_intervencao (fila do atendimento).
"""
from __future__ import annotations

from decimal import Decimal

from fechamento.banco import BancoPedidos, novo_evento_pedido_confirmado
from fechamento.logs import registrar
from fechamento.resiliencia import (Disjuntor, DisjuntorAberto, FalhaTransitoria, com_novas_tentativas, com_prazo)
from fechamento.servicos_simulados import EstoqueInsuficiente, PagamentoRecusado, ProvedorPagamento, ServicoEstoque

TOPICO = "aurora.pedidos.pedido-confirmado.v1"
PRAZO_PAGAMENTO_S = 0.5


class OrquestradorFechamento:
    def __init__(self, banco: BancoPedidos, estoque: ServicoEstoque, pagamento: ProvedorPagamento, disjuntor: Disjuntor | None = None):
        self.banco, self.estoque, self.pagamento = banco, estoque, pagamento
        self.disjuntor = disjuntor or Disjuntor("provedor-pagamento", limite_falhas=3, tempo_aberto_s=2.0)

    def executar(self, pedido: dict) -> str:
        pid, cid = pedido["pedido_id"], pedido["correlation_id"]
        self.banco.inserir_pedido(pedido)

        # Passo 1: reservar estoque
        try:
            com_novas_tentativas(lambda: self.estoque.reservar(pid, pedido["itens"]), nome="estoque.reservar")
        except EstoqueInsuficiente as e:
            self.banco.passo(pid, "reservar_estoque", f"falhou: sem estoque de {e}")
            return self._encerrar(pid, cid, "cancelado", "ESTOQUE_INSUFICIENTE")
        self.banco.passo(pid, "reservar_estoque", "ok")

        # Passo 2: autorizar pagamento (prazo + nova tentativa + disjuntor)
        try:
            autorizacao = com_novas_tentativas(
                lambda: self.disjuntor.chamar(
                    lambda: com_prazo(lambda: self.pagamento.autorizar(pid, Decimal(pedido["valor_total"])), PRAZO_PAGAMENTO_S)),
                nome="pagamento.autorizar")
        except PagamentoRecusado:
            self.banco.passo(pid, "autorizar_pagamento", "recusado")
            return self._compensar(pid, cid, "PAGAMENTO_RECUSADO")
        except DisjuntorAberto:
            self.banco.passo(pid, "autorizar_pagamento", "não chamado: disjuntor aberto")
            return self._compensar(pid, cid, "PAGAMENTO_INDISPONIVEL")
        except FalhaTransitoria as e:
            self.banco.passo(pid, "autorizar_pagamento", f"falhou: {e}")
            return self._compensar(pid, cid, "PAGAMENTO_INDISPONIVEL")
        self.banco.passo(pid, "autorizar_pagamento", f"ok ({autorizacao})")

        # Passo 3: confirmar e gravar o evento no outbox na mesma transação
        evento = novo_evento_pedido_confirmado(pedido, autorizacao)
        self.banco.mudar_situacao(pid, "confirmado", evento=evento, topico=TOPICO)
        self.banco.passo(pid, "confirmar_pedido", f"ok (evento {evento['evento_id']} no outbox)")
        registrar("saga", "pedido_confirmado", pedido_id=pid, correlation_id=cid, evento_id=evento["evento_id"])
        return "confirmado"

    def _compensar(self, pid: str, cid: str, motivo: str) -> str:
        try:
            com_novas_tentativas(lambda: self.estoque.liberar(pid), tentativas=3, nome="estoque.liberar")
        except FalhaTransitoria as e:
            self.banco.passo(pid, "compensar_liberar_estoque", f"falhou após 3 tentativas: {e}")
            registrar("saga", "ALERTA_requer_intervencao", pedido_id=pid, correlation_id=cid, motivo=motivo)
            return self._encerrar(pid, cid, "requer_intervencao", f"{motivo}; COMPENSACAO_FALHOU")
        self.banco.passo(pid, "compensar_liberar_estoque", "ok")
        return self._encerrar(pid, cid, "cancelado", motivo)

    def _encerrar(self, pid: str, cid: str, situacao: str, motivo: str) -> str:
        self.banco.mudar_situacao(pid, situacao, motivo)
        registrar("saga", f"pedido_{situacao}", pedido_id=pid, correlation_id=cid, motivo=motivo)
        return situacao
