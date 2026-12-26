"""SAGA orquestrada do fechamento de pedido.

Passos:            reservar estoque  ->  autorizar pagamento  ->  confirmar (+ outbox PedidoConfirmado.v1)
Compensações: liberar estoque após recusa ou indisponibilidade conhecida.
Uma autorização incerta exige conciliação. Se a gravação falhar, estornar antes de liberar.
Se a compensação também falhar, o pedido vai para requer_intervencao (fila do atendimento).
"""
from __future__ import annotations

import sqlite3
from decimal import Decimal

from fechamento.banco import BancoPedidos, novo_evento_pedido_confirmado
from fechamento.logs import registrar
from fechamento.resiliencia import (Disjuntor, DisjuntorAberto, FalhaTransitoria, PrazoEsgotado, com_novas_tentativas, com_prazo)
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
        except FalhaTransitoria:
            self.banco.passo(pid, "reservar_estoque", "reserva não confirmada")
            return self._encerrar(pid, cid, "requer_intervencao", "RESERVA_INDETERMINADA")
        except EstoqueInsuficiente as e:
            self.banco.passo(pid, "reservar_estoque", f"falhou: sem estoque de {e}")
            return self._encerrar(pid, cid, "cancelado", "ESTOQUE_INSUFICIENTE")
        self.banco.passo(pid, "reservar_estoque", "ok")

        # Passo 2: autorizar pagamento (prazo + nova tentativa + disjuntor)

        # Esgotar o prazo de espera não cancela a execução no provedor.
        incerto = False

        def autorizar():
            nonlocal incerto
            try:
                return self.disjuntor.chamar(
                    lambda: com_prazo(lambda: self.pagamento.autorizar(pid, Decimal(pedido["valor_total"])),
                                      PRAZO_PAGAMENTO_S))
            except PrazoEsgotado:
                incerto = True
                raise

        try:
            autorizacao = com_novas_tentativas(autorizar, nome="pagamento.autorizar")
        except PagamentoRecusado:
            if incerto:
                # A recusa da nova tentativa não esclarece a autorização anterior.
                self.banco.passo(pid, "autorizar_pagamento", "recusa após perda de resposta")
                return self._encerrar(pid, cid, "requer_intervencao", "PAGAMENTO_INDETERMINADO")
            self.banco.passo(pid, "autorizar_pagamento", "recusado")
            return self._compensar(pid, cid, "PAGAMENTO_RECUSADO")
        except (DisjuntorAberto, FalhaTransitoria) as e:
            self.banco.passo(pid, "autorizar_pagamento", f"falhou: {e}")
            if incerto:
                return self._encerrar(pid, cid, "requer_intervencao", "PAGAMENTO_INDETERMINADO")
            return self._compensar(pid, cid, "PAGAMENTO_INDISPONIVEL")
        self.banco.passo(pid, "autorizar_pagamento", f"ok ({autorizacao})")

        # Passo 3: confirmar e gravar o evento no outbox na mesma transação
        evento = novo_evento_pedido_confirmado(pedido, autorizacao)
        try:
            self.banco.mudar_situacao(pid, "confirmado", evento=evento, topico=TOPICO)
        except sqlite3.Error:
            # A transação local foi revertida. Desfazer o pagamento antes de devolver o saldo.
            try:
                com_novas_tentativas(lambda: self.pagamento.estornar(pid), nome="pagamento.estornar")
            except FalhaTransitoria:
                self.banco.passo(pid, "estornar_pagamento", "falhou")
                return self._encerrar(pid, cid, "requer_intervencao", "ESTORNO_PENDENTE")
            self.banco.passo(pid, "estornar_pagamento", "ok")
            return self._compensar(pid, cid, "CONFIRMACAO_FALHOU")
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
