"""Camada de aplicação: caso de uso Criar Pedido com efeito único por Idempotency-Key."""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from decimal import Decimal

from pedidos.dominio.pedido import ItemPedido, Pedido
from pedidos.infra.repositorio import RepositorioPedidos


class ChaveReutilizadaComOutroCorpo(Exception):
    pass


@dataclass
class ResultadoCriacao:
    pedido: Pedido
    repetido: bool


def _impressao_digital(dados: dict) -> str:
    texto = json.dumps(dados, sort_keys=True, default=str)
    return hashlib.sha256(texto.encode()).hexdigest()


class CriarPedido:
    def __init__(self, repositorio: RepositorioPedidos):
        self.repositorio = repositorio

    def executar(self, chave_idempotencia: str, cliente_id: str, canal: str, itens: list[dict]) -> ResultadoCriacao:
        impressao = _impressao_digital({"cliente_id": cliente_id, "canal": canal, "itens": itens})
        # A chave de outra conta não pode causar conflito nem recuperar este pedido.
        chave_idempotencia = _impressao_digital({"cliente": cliente_id, "chave": chave_idempotencia})
        with self.repositorio.transacao():
            existente = self.repositorio.buscar_por_chave(chave_idempotencia)
            if existente:
                pedido_id, impressao_salva = existente
                if impressao_salva != impressao:
                    raise ChaveReutilizadaComOutroCorpo()
                return ResultadoCriacao(self.repositorio.obter(pedido_id), repetido=True)

            pedido = Pedido.criar(
                cliente_id=cliente_id,
                canal=canal,
                itens=[ItemPedido(i["sku"], int(i["quantidade"]), Decimal(str(i["preco_unitario"]))) for i in itens],
            )
            self.repositorio.salvar(pedido, chave_idempotencia, impressao)
            return ResultadoCriacao(pedido, repetido=False)
