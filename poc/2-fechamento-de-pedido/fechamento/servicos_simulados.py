"""Estoque e provedor de pagamento simulados, com modos de falha controláveis pela demonstração."""
from __future__ import annotations

import time
import threading
from collections import Counter
import uuid
from decimal import Decimal

from fechamento.logs import registrar
from fechamento.resiliencia import FalhaTransitoria, RecusaDeNegocio


class EstoqueInsuficiente(Exception):
    pass


class PagamentoRecusado(RecusaDeNegocio):
    pass


class ServicoEstoque:
    def __init__(self, saldo: dict[str, int]):
        self._trava = threading.Lock()
        self.saldo = dict(saldo)
        self.reservas: dict[str, list[tuple[str, int]]] = {}
        self.falhar_liberacao = False

    def reservar(self, pedido_id: str, itens: list[dict]) -> None:
        quantidades = Counter()
        for item in itens:
            if item["quantidade"] <= 0:
                raise ValueError("Quantidade inválida")
            quantidades[item["sku"]] += item["quantidade"]
        with self._trava:
            if pedido_id in self.reservas:
                return
            for sku, qtd in quantidades.items():
                if self.saldo.get(sku, 0) < qtd:
                    raise EstoqueInsuficiente(sku)
            for sku, qtd in quantidades.items():
                self.saldo[sku] -= qtd
            self.reservas[pedido_id] = list(quantidades.items())
        registrar("estoque", "reservado", pedido_id=pedido_id, saldo=self.saldo)

    def liberar(self, pedido_id: str) -> None:
        if self.falhar_liberacao:
            raise FalhaTransitoria("serviço de estoque indisponível")
        with self._trava:
            for sku, qtd in self.reservas.pop(pedido_id, []):
                self.saldo[sku] += qtd
        registrar("estoque", "liberado", pedido_id=pedido_id, saldo=self.saldo)


class ProvedorPagamento:
    """Modos: normal | recusar | fora_do_ar | lento."""

    def __init__(self):
        self.modo = "normal"
        self.chamadas = 0
        self.autorizacoes: dict[str, str] = {}

    def estornar(self, pedido_id: str) -> None:
        if self.modo == "falhar_estorno":
            raise FalhaTransitoria("Estorno indisponível")
        self.autorizacoes.pop(pedido_id, None)

    def autorizar(self, pedido_id: str, valor: Decimal) -> str:
        self.chamadas += 1
        if self.modo == "fora_do_ar":
            raise FalhaTransitoria("provedor de pagamento respondeu 503")
        if self.modo == "lento":
            time.sleep(1.0)
        if self.modo == "recusar":
            raise PagamentoRecusado("cartão recusado pelo emissor")
        # a chave de idempotência enviada ao provedor é o pedido_id: nova tentativa não gera 2ª autorização
        return self.autorizacoes.setdefault(pedido_id, f"AUT-{uuid.uuid4().hex[:6].upper()}")
