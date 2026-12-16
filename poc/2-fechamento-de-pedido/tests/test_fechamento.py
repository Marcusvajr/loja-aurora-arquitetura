import json
import time

import pytest
from moto import mock_aws

from fechamento.montagem import montar, pedido


@pytest.fixture
def s():
    with mock_aws():
        yield montar(tempo_aberto_s=0.3)


def test_caminho_feliz_emite_uma_nota(s):
    p = pedido()
    assert s.saga.executar(p) == "confirmado"
    assert s.relay.publicar_pendentes() == 1
    s.fiscal.processar_fila()
    assert len(s.fiscal.notas(p["pedido_id"])) == 1


def test_pagamento_recusado_libera_estoque(s):
    antes = s.estoque.saldo["LIQ-0001"]
    s.pagamento.modo = "recusar"
    assert s.saga.executar(pedido()) == "cancelado"
    assert s.estoque.saldo["LIQ-0001"] == antes


def test_estoque_insuficiente_cancela_sem_chamar_pagamento(s):
    p = pedido(itens=[{"sku": "FONE-0099", "quantidade": 2, "preco_unitario": "199.00"}], valor="398.00")
    assert s.saga.executar(p) == "cancelado"
    assert s.banco.situacao(p["pedido_id"])[1] == "ESTOQUE_INSUFICIENTE"
    assert s.pagamento.chamadas == 0


def test_disjuntor_abre_e_falha_rapido_depois_fecha(s):
    s.pagamento.modo = "fora_do_ar"
    s.saga.executar(pedido())
    assert s.saga.disjuntor.estado == "aberto"
    chamadas = s.pagamento.chamadas
    s.saga.executar(pedido())
    assert s.pagamento.chamadas == chamadas  # não chamou o provedor
    s.pagamento.modo = "normal"
    time.sleep(0.35)
    assert s.saga.executar(pedido()) == "confirmado"
    assert s.saga.disjuntor.estado == "fechado"


def test_prazo_esgotado_conta_como_falha(s):
    s.pagamento.modo = "lento"
    assert s.saga.executar(pedido()) == "cancelado"
    assert s.saga.disjuntor.estado == "aberto"


def test_compensacao_falha_vai_para_requer_intervencao(s):
    s.pagamento.modo = "recusar"
    s.estoque.falhar_liberacao = True
    p = pedido()
    assert s.saga.executar(p) == "requer_intervencao"


def test_evento_repetido_gera_uma_so_nota(s):
    p = pedido()
    s.saga.executar(p)
    s.relay.publicar_pendentes(falhar_antes_de_marcar=True)
    s.relay.publicar_pendentes()
    s.fiscal.processar_fila()
    assert len(s.fiscal.notas(p["pedido_id"])) == 1


def test_mensagem_invalida_vai_para_dlq(s):
    s.mensageria.publicar(json.dumps({"tipo": "PedidoConfirmado"}))
    s.fiscal.processar_fila()
    assert len(s.mensageria.mensagens_na_dlq("aurora-fiscal-pedido-confirmado")) == 1
    assert s.fiscal.notas() == []


def test_evento_publicado_cumpre_contrato(s):
    from fechamento.consumidores import VALIDADOR
    s.saga.executar(pedido())
    _, _, evento = s.banco.pendentes_outbox()[0]
    VALIDADOR.validate(json.loads(evento))
