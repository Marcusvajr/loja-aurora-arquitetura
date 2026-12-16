"""Demonstração da POC 3, opção B: função acionada por evento simulada pelo Moto."""
import io
import json
import urllib.parse

from moto import mock_aws
from PIL import Image

from funcao.executor_local import drenar_fila
from infra.recursos import BUCKET_MINIATURAS, BUCKET_ORIGINAIS, criar


def foto_de_produto(largura: int, altura: int) -> bytes:
    img = Image.linear_gradient("L").resize((largura, altura)).convert("RGB")  # imagem de teste com gradiente
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=90)
    return buf.getvalue()


with mock_aws():
    r = criar()
    s3, sqs = r["s3"], r["sqs"]
    print("### 1. Recursos criados (infra/recursos.py, espelho do infra/template.yaml)")
    print("buckets:", [b["Name"] for b in s3.list_buckets()["Buckets"]])
    print("filas:  ", [u.rsplit("/", 1)[1] for u in sqs.list_queues()["QueueUrls"]])
    print("redrive:", sqs.get_queue_attributes(QueueUrl=r["fila"], AttributeNames=["RedrivePolicy"])["Attributes"]["RedrivePolicy"])

    print("\n### 2. Upload de uma foto de produto 1600x1200 -> evento S3 -> fila -> função")
    s3.put_object(Bucket=BUCKET_ORIGINAIS, Key="produtos/LIQ-0001/frente.jpg", Body=foto_de_produto(1600, 1200), ContentType="image/jpeg")
    drenar_fila(sqs, r["fila"])
    for obj in s3.list_objects_v2(Bucket=BUCKET_MINIATURAS).get("Contents", []):
        dados = s3.get_object(Bucket=BUCKET_MINIATURAS, Key=obj["Key"])["Body"].read()
        img = Image.open(io.BytesIO(dados))
        print(f"miniatura gerada: s3://{BUCKET_MINIATURAS}/{obj['Key']}  formato={img.format}  dimensões={img.size[0]}x{img.size[1]}  {len(dados)} bytes")

    print("\n### 3. Upload de um arquivo corrompido -> 3 tentativas -> DLQ")
    s3.put_object(Bucket=BUCKET_ORIGINAIS, Key="produtos/PAN-0420/frente.jpg", Body=b"isto nao e um jpeg", ContentType="image/jpeg")
    drenar_fila(sqs, r["fila"])
    na_fila = sqs.get_queue_attributes(QueueUrl=r["fila"], AttributeNames=["ApproximateNumberOfMessages"])["Attributes"]["ApproximateNumberOfMessages"]
    dlq = sqs.receive_message(QueueUrl=r["dlq"], MaxNumberOfMessages=10).get("Messages", [])
    print(f"mensagens restantes na fila principal: {na_fila}")
    print(f"mensagens na DLQ: {len(dlq)}")
    for m in dlq:
        reg = json.loads(m["Body"])["Records"][0]
        print(f"  DLQ -> objeto s3://{reg['s3']['bucket']['name']}/{urllib.parse.unquote_plus(reg['s3']['object']['key'])} ({reg['eventName']})")
    print(f"miniaturas no bucket: {[o['Key'] for o in s3.list_objects_v2(Bucket=BUCKET_MINIATURAS).get('Contents', [])]}")
