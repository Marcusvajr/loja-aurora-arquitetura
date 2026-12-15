"""Banco do serviço de Pedidos: pedidos, histórico da SAGA e outbox na MESMA transação."""
from __future__ import annotations

import json
import sqlite3
import threading
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone


class BancoPedidos:
    def __init__(self):
        self.con = sqlite3.connect(":memory:", check_same_thread=False, isolation_level=None)
        self._trava = threading.RLock()
        self.con.executescript(
            """
            CREATE TABLE pedidos (id TEXT PRIMARY KEY, situacao TEXT, motivo TEXT, dados TEXT);
            CREATE TABLE saga_passos (pedido_id TEXT, passo TEXT, resultado TEXT, em TEXT);
            CREATE TABLE outbox (id TEXT PRIMARY KEY, topico TEXT, evento TEXT, publicado INTEGER DEFAULT 0);
            """
        )

    @contextmanager
    def transacao(self):
        with self._trava:
            self.con.execute("BEGIN")
            try:
                yield self.con
                self.con.execute("COMMIT")
            except Exception:
                self.con.execute("ROLLBACK")
                raise

    def inserir_pedido(self, pedido: dict) -> None:
        with self.transacao() as c:
            c.execute("INSERT INTO pedidos VALUES (?, 'recebido', NULL, ?)", (pedido["pedido_id"], json.dumps(pedido)))

    def passo(self, pedido_id: str, passo: str, resultado: str) -> None:
        with self.transacao() as c:
            c.execute("INSERT INTO saga_passos VALUES (?, ?, ?, ?)", (pedido_id, passo, resultado, datetime.now(timezone.utc).isoformat()))

    def mudar_situacao(self, pedido_id: str, situacao: str, motivo: str | None = None, evento: dict | None = None, topico: str = "") -> None:
        """Atualiza o pedido e, se houver evento, grava no outbox na mesma transação (padrão outbox)."""
        with self.transacao() as c:
            c.execute("UPDATE pedidos SET situacao = ?, motivo = ? WHERE id = ?", (situacao, motivo, pedido_id))
            if evento:
                c.execute("INSERT INTO outbox (id, topico, evento) VALUES (?, ?, ?)", (evento["evento_id"], topico, json.dumps(evento)))

    def situacao(self, pedido_id: str) -> tuple[str, str | None]:
        return self.con.execute("SELECT situacao, motivo FROM pedidos WHERE id = ?", (pedido_id,)).fetchone()

    def historico(self, pedido_id: str) -> list[tuple[str, str]]:
        return self.con.execute("SELECT passo, resultado FROM saga_passos WHERE pedido_id = ? ORDER BY rowid", (pedido_id,)).fetchall()

    def pendentes_outbox(self) -> list[tuple[str, str, str]]:
        return self.con.execute("SELECT id, topico, evento FROM outbox WHERE publicado = 0 ORDER BY rowid").fetchall()

    def marcar_publicado(self, evento_id: str) -> None:
        with self.transacao() as c:
            c.execute("UPDATE outbox SET publicado = 1 WHERE id = ?", (evento_id,))


def novo_evento_pedido_confirmado(pedido: dict, autorizacao: str) -> dict:
    return {
        "evento_id": str(uuid.uuid4()),
        "tipo": "PedidoConfirmado",
        "versao": 1,
        "ocorrido_em": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "correlation_id": pedido["correlation_id"],
        "produtor": "servico-pedidos",
        "dados": {
            "pedido_id": pedido["pedido_id"],
            "cliente_id": pedido["cliente_id"],
            "canal": pedido["canal"],
            "itens": pedido["itens"],
            "valor_total": pedido["valor_total"],
            "autorizacao_pagamento": autorizacao,
            "endereco_entrega": pedido["endereco_entrega"],
        },
    }
