"""Verifica a ligação dos recursos do SAM sem criar nada na AWS."""
from pathlib import Path

import yaml

from funcao.handler import TAMANHO


def test_configuracao_da_fila_e_da_funcao():
    arquivo = Path(__file__).resolve().parents[1] / "infra" / "template.yaml"
    # BaseLoader lê os valores das referências do CloudFormation sem resolvê-las.
    recursos = yaml.load(arquivo.read_text(encoding="utf-8"), Loader=yaml.BaseLoader)["Resources"]
    origem = recursos["BucketOriginais"]["Properties"]
    aviso, = origem["NotificationConfiguration"]["QueueConfigurations"]
    assert aviso["Event"] == "s3:ObjectCreated:*"
    assert aviso["Filter"]["S3Key"]["Rules"] == [{"Name": "prefix", "Value": "produtos/"}]
    funcao = recursos["FuncaoMiniaturas"]["Properties"]
    gatilho = funcao["Events"]["Fila"]["Properties"]
    assert aviso["Queue"] == gatilho["Queue"] == "FilaEventos.Arn"
    assert gatilho["FunctionResponseTypes"] == ["ReportBatchItemFailures"]
    assert int(gatilho["ScalingConfig"]["MaximumConcurrency"]) <= int(funcao["ReservedConcurrentExecutions"])
    variaveis = funcao["Environment"]["Variables"]
    assert variaveis["BUCKET_ORIGINAIS"] == "BucketOriginais"
    assert variaveis["BUCKET_MINIATURAS"] == "BucketMiniaturas"
    assert int(variaveis["MINIATURA_TAMANHO"]) == TAMANHO
    fila = recursos["FilaEventos"]["Properties"]
    janela = int(gatilho.get("MaximumBatchingWindowInSeconds", 0))
    assert int(fila["VisibilityTimeout"]) >= 6 * int(funcao["Timeout"]) + janela
    assert fila["RedrivePolicy"]["deadLetterTargetArn"] == "FilaEventosDLQ.Arn"
    assert int(fila["RedrivePolicy"]["maxReceiveCount"]) >= 5
    dimensao, = recursos["AlarmeDLQ"]["Properties"]["Dimensions"]
    assert dimensao == {"Name": "QueueName", "Value": "FilaEventosDLQ.QueueName"}
