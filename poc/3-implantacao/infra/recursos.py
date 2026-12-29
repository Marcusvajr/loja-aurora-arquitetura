"""Simula buckets e filas no Moto. Usa visibilidade zero e três recebimentos para acelerar a demonstração."""
import json

import boto3

REGIAO = "sa-east-1"
BUCKET_ORIGINAIS = "aurora-catalogo-imagens-originais"
BUCKET_MINIATURAS = "aurora-catalogo-imagens-miniaturas"
FILA = "aurora-miniaturas-eventos"
DLQ = "aurora-miniaturas-eventos-dlq"
MAX_RECEBIMENTOS = 3


def criar() -> dict:
    s3 = boto3.client("s3", region_name=REGIAO)
    sqs = boto3.client("sqs", region_name=REGIAO)
    for b in (BUCKET_ORIGINAIS, BUCKET_MINIATURAS):
        s3.create_bucket(Bucket=b, CreateBucketConfiguration={"LocationConstraint": REGIAO})
    dlq = sqs.create_queue(QueueName=DLQ)["QueueUrl"]
    dlq_arn = sqs.get_queue_attributes(QueueUrl=dlq, AttributeNames=["QueueArn"])["Attributes"]["QueueArn"]
    fila = sqs.create_queue(QueueName=FILA, Attributes={
        "VisibilityTimeout": "0",
        "RedrivePolicy": json.dumps({"deadLetterTargetArn": dlq_arn, "maxReceiveCount": str(MAX_RECEBIMENTOS)}),
    })["QueueUrl"]
    fila_arn = sqs.get_queue_attributes(QueueUrl=fila, AttributeNames=["QueueArn"])["Attributes"]["QueueArn"]
    s3.put_bucket_notification_configuration(Bucket=BUCKET_ORIGINAIS, NotificationConfiguration={
        "QueueConfigurations": [{"QueueArn": fila_arn, "Events": ["s3:ObjectCreated:*"],
                                 "Filter": {"Key": {"FilterRules": [{"Name": "prefix", "Value": "produtos/"}]}}}]})
    return {"s3": s3, "sqs": sqs, "fila": fila, "dlq": dlq}
