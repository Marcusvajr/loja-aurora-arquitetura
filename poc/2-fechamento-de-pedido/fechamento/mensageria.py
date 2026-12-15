"""Infraestrutura de mensageria simulada com Moto: tópico SNS, uma fila SQS por consumidor, cada uma com DLQ."""
from __future__ import annotations

import json

import boto3

from fechamento.banco import BancoPedidos
from fechamento.logs import registrar

REGIAO = "sa-east-1"
MAX_RECEBIMENTOS = 3


class Mensageria:
    def __init__(self, topico_nome: str, consumidores: list[str]):
        self.sns = boto3.client("sns", region_name=REGIAO)
        self.sqs = boto3.client("sqs", region_name=REGIAO)
        self.topico_arn = self.sns.create_topic(Name=topico_nome.replace(".", "-"))["TopicArn"]
        self.filas: dict[str, str] = {}
        self.dlqs: dict[str, str] = {}
        for nome in consumidores:
            dlq = self.sqs.create_queue(QueueName=f"{nome}-dlq")["QueueUrl"]
            dlq_arn = self._arn(dlq)
            fila = self.sqs.create_queue(QueueName=nome, Attributes={
                "VisibilityTimeout": "0",  # a demo reprocessa imediatamente; em produção, 30 s
                "RedrivePolicy": json.dumps({"deadLetterTargetArn": dlq_arn, "maxReceiveCount": str(MAX_RECEBIMENTOS)}),
            })["QueueUrl"]
            self.sns.subscribe(TopicArn=self.topico_arn, Protocol="sqs", Endpoint=self._arn(fila),
                               Attributes={"RawMessageDelivery": "true"})
            self.filas[nome], self.dlqs[nome] = fila, dlq

    def _arn(self, url: str) -> str:
        return self.sqs.get_queue_attributes(QueueUrl=url, AttributeNames=["QueueArn"])["Attributes"]["QueueArn"]

    def publicar(self, corpo: str) -> None:
        self.sns.publish(TopicArn=self.topico_arn, Message=corpo)

    def mensagens_na_dlq(self, consumidor: str) -> list[str]:
        r = self.sqs.receive_message(QueueUrl=self.dlqs[consumidor], MaxNumberOfMessages=10)
        return [m["Body"] for m in r.get("Messages", [])]


class RelayOutbox:
    """Lê o outbox e publica no tópico. Entrega pelo menos uma vez: se cair entre publicar e marcar, republica."""

    def __init__(self, banco: BancoPedidos, mensageria: Mensageria):
        self.banco, self.mensageria = banco, mensageria

    def publicar_pendentes(self, falhar_antes_de_marcar: bool = False) -> int:
        n = 0
        for evento_id, topico, evento in self.banco.pendentes_outbox():
            self.mensageria.publicar(evento)
            registrar("relay-outbox", "publicado", evento_id=evento_id, topico=topico,
                      correlation_id=json.loads(evento)["correlation_id"])
            n += 1
            if falhar_antes_de_marcar:
                registrar("relay-outbox", "queda_simulada_antes_de_marcar", evento_id=evento_id)
                return n
            self.banco.marcar_publicado(evento_id)
        return n
