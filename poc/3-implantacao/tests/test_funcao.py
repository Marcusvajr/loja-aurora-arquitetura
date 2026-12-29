import io
import json
from urllib.parse import quote_plus

import pytest
from moto import mock_aws
from PIL import Image

from funcao.executor_local import drenar_fila
from funcao.handler import ImagemInvalida, gerar_miniatura, handler
from infra.recursos import BUCKET_MINIATURAS, BUCKET_ORIGINAIS, criar


def jpeg(w, h):
    b = io.BytesIO()
    Image.new("RGB", (w, h), "white").save(b, format="JPEG")
    return b.getvalue()


@pytest.fixture
def r():
    with mock_aws():
        yield criar()


def test_miniatura_respeita_tamanho_e_proporcao():
    img = Image.open(io.BytesIO(gerar_miniatura(jpeg(1600, 1200))))
    assert img.size == (256, 192) and img.format == "WEBP"


def test_arquivo_invalido_levanta_erro():
    with pytest.raises(ImagemInvalida):
        gerar_miniatura(b"texto")


def test_upload_gera_miniatura(r):
    r["s3"].put_object(Bucket=BUCKET_ORIGINAIS, Key="produtos/A/1.jpg", Body=jpeg(800, 800))
    drenar_fila(r["sqs"], r["fila"])
    chaves = [o["Key"] for o in r["s3"].list_objects_v2(Bucket=BUCKET_MINIATURAS)["Contents"]]
    assert chaves == ["produtos/A/1.jpg-256.webp"]


def test_upload_fora_do_prefixo_nao_aciona(r):
    r["s3"].put_object(Bucket=BUCKET_ORIGINAIS, Key="banners/home.jpg", Body=jpeg(800, 800))
    drenar_fila(r["sqs"], r["fila"])
    assert "Contents" not in r["s3"].list_objects_v2(Bucket=BUCKET_MINIATURAS)


def test_arquivo_corrompido_vai_para_dlq(r):
    r["s3"].put_object(Bucket=BUCKET_ORIGINAIS, Key="produtos/B/1.jpg", Body=b"corrompido")
    drenar_fila(r["sqs"], r["fila"])
    assert len(r["sqs"].receive_message(QueueUrl=r["dlq"]).get("Messages", [])) == 1


def evento(chave, bucket=BUCKET_ORIGINAIS):
    return json.dumps({"Records": [{"s3": {"bucket": {"name": bucket},
                                           "object": {"key": quote_plus(chave)}}}]})


def test_lote_misto_preserva_sucessos_e_isola_erros(r):
    r["s3"].put_object(Bucket=BUCKET_ORIGINAIS, Key="produtos/C/foto nova.jpg", Body=jpeg(400, 400))
    corpos = ["{", "{}", evento("produtos/C/ausente.jpg"), evento("produtos/C/foto nova.jpg"),
              json.dumps({"Event": "s3:TestEvent"})]
    lote = {"Records": [{"messageId": str(i), "body": corpo} for i, corpo in enumerate(corpos)]}
    assert handler(lote) == {"batchItemFailures": [{"itemIdentifier": str(i)} for i in range(3)]}
    obj = r["s3"].get_object(Bucket=BUCKET_MINIATURAS, Key="produtos/C/foto nova.jpg-256.webp")
    assert obj["ContentType"] == "image/webp"


def test_json_invalido_vai_para_dlq(r):
    r["sqs"].send_message(QueueUrl=r["fila"], MessageBody="{")
    drenar_fila(r["sqs"], r["fila"])
    assert r["sqs"].receive_message(QueueUrl=r["dlq"])["Messages"][0]["Body"] == "{"


def test_fotos_com_mesmo_nome_e_extensoes_distintas_nao_se_sobrescrevem(r):
    png = io.BytesIO()
    Image.new("RGB", (400, 800), "blue").save(png, format="PNG")
    for nome, dados in [("frente.jpg", jpeg(800, 400)), ("frente.png", png.getvalue())]:
        r["s3"].put_object(Bucket=BUCKET_ORIGINAIS, Key=f"produtos/A/{nome}", Body=dados)
    drenar_fila(r["sqs"], r["fila"])
    objetos = r["s3"].list_objects_v2(Bucket=BUCKET_MINIATURAS)["Contents"]
    assert len(objetos) == 2
    for nome, esperado in [("frente.jpg", (256, 128)), ("frente.png", (128, 256))]:
        obj = r["s3"].get_object(Bucket=BUCKET_MINIATURAS, Key=f"produtos/A/{nome}-256.webp")
        with Image.open(io.BytesIO(obj["Body"].read())) as img:
            assert img.size == esperado


def test_reentrega_da_mesma_foto_mantem_uma_miniatura(r):
    chave = "produtos/A/maçã + pera.jpg"
    r["s3"].put_object(Bucket=BUCKET_ORIGINAIS, Key=chave, Body=jpeg(400, 300))
    drenar_fila(r["sqs"], r["fila"])
    assert r["s3"].list_objects_v2(Bucket=BUCKET_MINIATURAS)["KeyCount"] == 1
    r["sqs"].send_message(QueueUrl=r["fila"], MessageBody=evento(chave))
    drenar_fila(r["sqs"], r["fila"])
    assert not r["sqs"].receive_message(QueueUrl=r["dlq"]).get("Messages")
    objetos = r["s3"].list_objects_v2(Bucket=BUCKET_MINIATURAS)["Contents"]
    assert [o["Key"] for o in objetos] == [f"{chave}-256.webp"]


@pytest.mark.parametrize("bucket,chave", [
    (BUCKET_ORIGINAIS, "banners/home.jpg"),
    (BUCKET_MINIATURAS, "produtos/A/foto.jpg"),
])
def test_mensagem_direta_fora_da_origem_permitida_vai_para_dlq(r, bucket, chave):
    r["s3"].put_object(Bucket=bucket, Key=chave, Body=jpeg(300, 300))
    corpo = evento(chave, bucket)
    r["sqs"].send_message(QueueUrl=r["fila"], MessageBody=corpo)
    drenar_fila(r["sqs"], r["fila"])
    objetos = r["s3"].list_objects_v2(Bucket=BUCKET_MINIATURAS)
    assert objetos["KeyCount"] == (1 if bucket == BUCKET_MINIATURAS else 0)
    assert r["sqs"].receive_message(QueueUrl=r["dlq"])["Messages"][0]["Body"] == corpo
