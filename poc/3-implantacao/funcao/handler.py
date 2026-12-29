"""Função acionada por evento: gera a miniatura de cada imagem de produto enviada ao bucket de originais.

Contrato de uma função AWS Lambda com origem SQS (handler(event, context)), com
ReportBatchItemFailures: só as mensagens que falharam voltam para a fila.
Configuração por variável de ambiente (12 fatores, fator III).
"""
from __future__ import annotations

import io
import json
import os
import urllib.parse

import boto3
from botocore.exceptions import BotoCoreError, ClientError
from PIL import Image, UnidentifiedImageError

TAMANHO = int(os.environ.get("MINIATURA_TAMANHO", "256"))
BUCKET_ORIGEM = os.environ.get("BUCKET_ORIGINAIS", "aurora-catalogo-imagens-originais")
BUCKET_DESTINO = os.environ.get("BUCKET_MINIATURAS", "aurora-catalogo-imagens-miniaturas")
REGIAO = os.environ.get("AWS_REGION", "sa-east-1")


class ImagemInvalida(Exception):
    pass


def log(evento: str, **campos) -> None:
    print(json.dumps({"servico": "funcao-miniaturas", "evento": evento, **campos}, ensure_ascii=False), flush=True)


def gerar_miniatura(conteudo: bytes) -> bytes:
    try:
        imagem = Image.open(io.BytesIO(conteudo))
        imagem.load()
    except (UnidentifiedImageError, OSError) as e:
        raise ImagemInvalida("arquivo não é uma imagem válida") from e
    imagem = imagem.convert("RGB")
    imagem.thumbnail((TAMANHO, TAMANHO))
    saida = io.BytesIO()
    imagem.save(saida, format="WEBP", quality=80)
    return saida.getvalue()


def processar_registro_s3(s3, registro: dict) -> str:
    bucket = registro["s3"]["bucket"]["name"]
    chave = urllib.parse.unquote_plus(registro["s3"]["object"]["key"])
    if bucket != BUCKET_ORIGEM or not chave.startswith("produtos/") or chave.endswith("/"):
        raise ValueError("Origem fora do catálogo")
    original = s3.get_object(Bucket=bucket, Key=chave)["Body"].read()
    miniatura = gerar_miniatura(original)
    # A extensão faz parte da identidade da foto. A reentrega reutiliza a chave.
    destino = f"{chave}-{TAMANHO}.webp"
    s3.put_object(Bucket=BUCKET_DESTINO, Key=destino, Body=miniatura, ContentType="image/webp")
    log("miniatura_gerada", origem=f"s3://{bucket}/{chave}", destino=f"s3://{BUCKET_DESTINO}/{destino}",
        bytes_original=len(original), bytes_miniatura=len(miniatura))
    return destino


def handler(event: dict, context=None) -> dict:
    s3 = boto3.client("s3", region_name=REGIAO)
    falhas = []
    for mensagem in event.get("Records", []):
        try:
            corpo = json.loads(mensagem["body"])
            if not isinstance(corpo, dict):
                raise ValueError("Evento não é um objeto")
            if corpo.get("Event") == "s3:TestEvent":
                log("evento_de_teste_ignorado")
                continue
            registros = corpo.get("Records")
            if not isinstance(registros, list) or not registros:
                raise ValueError("Nenhum registro do S3")
            for registro in registros:
                processar_registro_s3(s3, registro)
        except (ImagemInvalida, ValueError, TypeError, KeyError, ClientError,
                BotoCoreError, Image.DecompressionBombError, OSError) as e:
            log("falha", message_id=mensagem["messageId"], erro=type(e).__name__,
                tentativa=mensagem.get("attributes", {}).get("ApproximateReceiveCount"))
            falhas.append({"itemIdentifier": mensagem["messageId"]})
    return {"batchItemFailures": falhas}
