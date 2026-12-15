"""Camada de infraestrutura: persistência em SQLite (substituível por PostgreSQL)."""
from __future__ import annotations

import json
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime
from decimal import Decimal

from pedidos.dominio.pedido import ItemPedido, Pedido, SituacaoPedido


class RepositorioPedidos:
    def __init__(self, caminho: str = ":memory:"):
        self._con = sqlite3.connect(caminho, check_same_thread=False, isolation_level=None)
        self._trava = threading.RLock()
        self._con.executescript(
            """
            CREATE TABLE IF NOT EXISTS pedidos (
                id TEXT PRIMARY KEY, cliente_id TEXT, canal TEXT, situacao TEXT,
                criado_em TEXT, itens TEXT);
            CREATE TABLE IF NOT EXISTS chaves_idempotencia (
                chave TEXT PRIMARY KEY, pedido_id TEXT, impressao TEXT);
            """
        )

    @contextmanager
    def transacao(self):
        with self._trava:
            self._con.execute("BEGIN IMMEDIATE")
            try:
                yield
                self._con.execute("COMMIT")
            except Exception:
                self._con.execute("ROLLBACK")
                raise

    def buscar_por_chave(self, chave: str):
        return self._con.execute(
            "SELECT pedido_id, impressao FROM chaves_idempotencia WHERE chave = ?", (chave,)
        ).fetchone()

    def salvar(self, pedido: Pedido, chave: str, impressao: str) -> None:
        itens = [{"sku": i.sku, "quantidade": i.quantidade, "preco_unitario": str(i.preco_unitario)} for i in pedido.itens]
        self._con.execute(
            "INSERT INTO pedidos VALUES (?, ?, ?, ?, ?, ?)",
            (pedido.id, pedido.cliente_id, pedido.canal, pedido.situacao.value, pedido.criado_em.isoformat(), json.dumps(itens)),
        )
        self._con.execute("INSERT INTO chaves_idempotencia VALUES (?, ?, ?)", (chave, pedido.id, impressao))

    def obter(self, pedido_id: str) -> Pedido | None:
        with self._trava:
            linha = self._con.execute("SELECT * FROM pedidos WHERE id = ?", (pedido_id,)).fetchone()
        if not linha:
            return None
        id_, cliente_id, canal, situacao, criado_em, itens = linha
        return Pedido(
            id=id_, cliente_id=cliente_id, canal=canal, situacao=SituacaoPedido(situacao),
            criado_em=datetime.fromisoformat(criado_em),
            itens=[ItemPedido(i["sku"], i["quantidade"], Decimal(i["preco_unitario"])) for i in json.loads(itens)],
        )

    def contar(self) -> int:
        return self._con.execute("SELECT COUNT(*) FROM pedidos").fetchone()[0]
