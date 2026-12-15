"""Camada de domínio: regras do pedido, sem dependência de framework."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from decimal import Decimal
from enum import Enum
import uuid


class RegraDePedidoViolada(Exception):
    """Erro de negócio: o pedido não atende a uma regra do domínio."""

    def __init__(self, codigo: str, mensagem: str):
        super().__init__(mensagem)
        self.codigo = codigo
        self.mensagem = mensagem


class SituacaoPedido(str, Enum):
    RECEBIDO = "recebido"
    CONFIRMADO = "confirmado"
    CANCELADO = "cancelado"
    REQUER_INTERVENCAO = "requer_intervencao"


MAX_ITENS = 20
MAX_QUANTIDADE_POR_ITEM = 10


@dataclass(frozen=True)
class ItemPedido:
    sku: str
    quantidade: int
    preco_unitario: Decimal

    @property
    def subtotal(self) -> Decimal:
        return self.preco_unitario * self.quantidade


@dataclass
class Pedido:
    cliente_id: str
    itens: list[ItemPedido]
    canal: str
    id: str = field(default_factory=lambda: f"PED-{uuid.uuid4().hex[:10].upper()}")
    situacao: SituacaoPedido = SituacaoPedido.RECEBIDO
    criado_em: datetime = field(default_factory=lambda: datetime.now(timezone.utc))

    @classmethod
    def criar(cls, cliente_id: str, itens: list[ItemPedido], canal: str) -> "Pedido":
        if not itens:
            raise RegraDePedidoViolada("PEDIDO_SEM_ITENS", "O pedido precisa ter pelo menos um item.")
        if len(itens) > MAX_ITENS:
            raise RegraDePedidoViolada("PEDIDO_COM_ITENS_DEMAIS", f"O pedido aceita no máximo {MAX_ITENS} itens.")
        skus = [i.sku for i in itens]
        if len(set(skus)) != len(skus):
            raise RegraDePedidoViolada("SKU_REPETIDO", "Cada SKU deve aparecer uma única vez no pedido.")
        for item in itens:
            if item.quantidade < 1 or item.quantidade > MAX_QUANTIDADE_POR_ITEM:
                raise RegraDePedidoViolada(
                    "QUANTIDADE_INVALIDA",
                    f"A quantidade do SKU {item.sku} deve ficar entre 1 e {MAX_QUANTIDADE_POR_ITEM}.",
                )
            if item.preco_unitario <= 0:
                raise RegraDePedidoViolada("PRECO_INVALIDO", f"O preço do SKU {item.sku} deve ser positivo.")
        return cls(cliente_id=cliente_id, itens=list(itens), canal=canal)

    @property
    def valor_total(self) -> Decimal:
        return sum((i.subtotal for i in self.itens), Decimal("0"))
