"""Faz o papel do mapeamento de origem de eventos SQS -> Lambda: lê a fila, chama o handler e apaga só o que deu certo."""
from __future__ import annotations

from funcao.handler import handler


def drenar_fila(sqs, fila_url: str, ciclos: int = 10) -> None:
    for _ in range(ciclos):
        r = sqs.receive_message(QueueUrl=fila_url, MaxNumberOfMessages=10, AttributeNames=["ApproximateReceiveCount"])
        mensagens = r.get("Messages", [])
        if not mensagens:
            return
        evento = {"Records": [{"messageId": m["MessageId"], "receiptHandle": m["ReceiptHandle"], "body": m["Body"],
                               "attributes": m.get("Attributes", {}), "eventSource": "aws:sqs"} for m in mensagens]}
        resposta = handler(evento)
        falharam = {f["itemIdentifier"] for f in resposta["batchItemFailures"]}
        for m in mensagens:
            if m["MessageId"] not in falharam:
                sqs.delete_message(QueueUrl=fila_url, ReceiptHandle=m["ReceiptHandle"])
