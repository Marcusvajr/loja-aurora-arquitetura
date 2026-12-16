"""Consumidores idempotentes de PedidoConfirmado.v1 (padrão inbox)."""
from __future__ import annotations

import json
import sqlite3
import uuid
from pathlib import Path

import yaml
from jsonschema import Draft202012Validator, ValidationError

from fechamento.logs import registrar
from fechamento.mensageria import Mensageria

_CONTRATO = yaml.safe_load((Path(__file__).resolve().parents[3] / "docs" / "pedido-confirmado.yaml").read_text(encoding="utf-8"))
VALIDADOR = Draft202012Validator(_CONTRATO["components"]["schemas"]["PedidoConfirmadoV1"])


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
                # não apaga: a mensagem volta e, no 3º recebimento, o SQS a move para a DLQ
                registrar(self.servico, "mensagem_invalida", recebimento=recebimento, erro=str(e)[:120])
                continue
            self.mensageria.sqs.delete_message(QueueUrl=url, ReceiptHandle=m["ReceiptHandle"])

    def _validar(self, corpo: str) -> dict:
        try:
            evento = json.loads(corpo)
            VALIDADOR.validate(evento)
            return evento
        except (json.JSONDecodeError, ValidationError) as e:
            raise MensagemInvalida(getattr(e, "message", str(e))) from e

    def _tratar_uma_vez(self, evento: dict) -> None:
        self.db.execute("BEGIN")
        try:
            self.db.execute("INSERT INTO inbox (evento_id) VALUES (?)", (evento["evento_id"],))
        except sqlite3.IntegrityError:
            self.db.execute("ROLLBACK")
            registrar(self.servico, "duplicada_ignorada", evento_id=evento["evento_id"], pedido_id=evento["dados"]["pedido_id"],
                      correlation_id=evento["correlation_id"])
            return
        self.efeito(evento)  # efeito de negócio na MESMA transação da inbox
        self.db.execute("COMMIT")


class ConsumidorNotaFiscal(ConsumidorIdempotente):
    servico, fila = "fiscal", "aurora-fiscal-pedido-confirmado"

    def ddl(self) -> str:
        return "CREATE TABLE notas (numero TEXT PRIMARY KEY, pedido_id TEXT, valor TEXT);"

    def efeito(self, evento: dict) -> None:
        numero = f"NF-{uuid.uuid4().int % 10**8:08d}"
        d = evento["dados"]
        self.db.execute("INSERT INTO notas VALUES (?, ?, ?)", (numero, d["pedido_id"], d["valor_total"]))
        registrar(self.servico, "nota_emitida", numero=numero, pedido_id=d["pedido_id"], correlation_id=evento["correlation_id"])

    def notas(self, pedido_id: str | None = None) -> list[tuple]:
        if pedido_id:
            return self.db.execute("SELECT * FROM notas WHERE pedido_id = ?", (pedido_id,)).fetchall()
        return self.db.execute("SELECT * FROM notas").fetchall()


class ConsumidorNotificacao(ConsumidorIdempotente):
    servico, fila = "notificacoes", "aurora-notificacoes-pedido-confirmado"

    def ddl(self) -> str:
        return "CREATE TABLE enviadas (pedido_id TEXT, canal TEXT);"

    def efeito(self, evento: dict) -> None:
        self.db.execute("INSERT INTO enviadas VALUES (?, 'push')", (evento["dados"]["pedido_id"],))
        registrar(self.servico, "push_enviado", pedido_id=evento["dados"]["pedido_id"], correlation_id=evento["correlation_id"])

    def enviadas(self) -> list[tuple]:
        return self.db.execute("SELECT * FROM enviadas").fetchall()
