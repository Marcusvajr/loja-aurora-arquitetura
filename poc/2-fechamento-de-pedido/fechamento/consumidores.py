"""Consumidores idempotentes de PedidoConfirmado.v1 (padrão inbox)."""
from __future__ import annotations

import json
import sqlite3
import uuid
from pathlib import Path

import yaml
from jsonschema import Draft202012Validator, FormatChecker, ValidationError

from fechamento.logs import registrar
from fechamento.mensageria import Mensageria

_CONTRATO = yaml.safe_load((Path(__file__).resolve().parents[3] / "docs" / "pedido-confirmado.yaml").read_text(encoding="utf-8"))
VALIDADOR = Draft202012Validator(_CONTRATO["components"]["schemas"]["PedidoConfirmadoV1"], format_checker=FormatChecker())


class MensagemInvalida(Exception):
    pass


class ConsumidorIdempotente:
    servico = "consumidor"
    fila = ""

    def __init__(self, mensageria: Mensageria):
        self.mensageria = mensageria
        self.db = sqlite3.connect(":memory:", check_same_thread=False, isolation_level=None)
        self.db.executescript("CREATE TABLE inbox (evento_id TEXT PRIMARY KEY, recebido_em TEXT DEFAULT CURRENT_TIMESTAMP);" + self.ddl())

    def ddl(self) -> str:
        return ""

    def processar_fila(self, maximo: int = 10) -> None:
        url = self.mensageria.filas[self.fila]
        for _ in range(maximo):
            r = self.mensageria.sqs.receive_message(QueueUrl=url, MaxNumberOfMessages=1, AttributeNames=["ApproximateReceiveCount"])
            msgs = r.get("Messages", [])
            if not msgs:
                return
            m = msgs[0]
            recebimento = m["Attributes"]["ApproximateReceiveCount"]
            try:
                evento = self._validar(m["Body"])
                self._tratar_uma_vez(evento)
            except MensagemInvalida as e:
                # Sem exclusão, o SQS encaminha à DLQ após o limite de recebimentos.
                registrar(self.servico, "mensagem_invalida", recebimento=recebimento, erro=str(e)[:120])
                continue
            self.mensageria.sqs.delete_message(QueueUrl=url, ReceiptHandle=m["ReceiptHandle"])

    def _validar(self, corpo: str) -> dict:
        try:
            evento = json.loads(corpo)
            VALIDADOR.validate(evento)
            return evento
        except (json.JSONDecodeError, ValidationError) as e:
            motivo = f"campo inválido em {e.json_path}" if isinstance(e, ValidationError) else "JSON inválido"
            raise MensagemInvalida(motivo) from e

    def _tratar_uma_vez(self, evento: dict) -> None:
        with self.db:  # reverte também a inbox se o efeito falhar
            self.db.execute("BEGIN")
            inserido = self.db.execute("INSERT INTO inbox (evento_id) VALUES (?) ON CONFLICT DO NOTHING",
                                       (evento["evento_id"],))
            if not inserido.rowcount:
                registrar(self.servico, "duplicada_ignorada", evento_id=evento["evento_id"],
                          pedido_id=evento["dados"]["pedido_id"], correlation_id=evento["correlation_id"])
                return
            self.efeito(evento)


class ConsumidorNotaFiscal(ConsumidorIdempotente):
    servico, fila = "fiscal", "aurora-fiscal-pedido-confirmado"

    def ddl(self) -> str:
        return "CREATE TABLE notas (numero TEXT PRIMARY KEY, pedido_id TEXT UNIQUE, valor TEXT);"

    def efeito(self, evento: dict) -> None:
        numero = f"NF-{uuid.uuid4().int % 10**8:08d}"
        d = evento["dados"]
        nota = self.db.execute("INSERT INTO notas VALUES (?, ?, ?) ON CONFLICT(pedido_id) DO NOTHING",
                               (numero, d["pedido_id"], d["valor_total"]))
        if not nota.rowcount:
            return
        registrar(self.servico, "nota_emitida", numero=numero, pedido_id=d["pedido_id"], correlation_id=evento["correlation_id"])

    def notas(self, pedido_id: str | None = None) -> list[tuple]:
        if pedido_id:
            return self.db.execute("SELECT * FROM notas WHERE pedido_id = ?", (pedido_id,)).fetchall()
        return self.db.execute("SELECT * FROM notas").fetchall()


class ConsumidorNotificacao(ConsumidorIdempotente):
    servico, fila = "notificacoes", "aurora-notificacoes-pedido-confirmado"

    def ddl(self) -> str:
        # Esta POC só envia a confirmação. Outros avisos precisam de uma chave por tipo.
        return "CREATE TABLE enviadas (pedido_id TEXT, canal TEXT, PRIMARY KEY (pedido_id, canal));"

    def efeito(self, evento: dict) -> None:
        pid = evento["dados"]["pedido_id"]
        aviso = self.db.execute(
            "INSERT INTO enviadas VALUES (?, 'push') ON CONFLICT(pedido_id, canal) DO NOTHING", (pid,)
        )
        if aviso.rowcount:
            registrar(self.servico, "push_enviado", pedido_id=pid, correlation_id=evento["correlation_id"])

    def enviadas(self) -> list[tuple]:
        return self.db.execute("SELECT * FROM enviadas").fetchall()
