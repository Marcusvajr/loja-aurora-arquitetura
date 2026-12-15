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
    p = pedido()
    pid = p["pedido_id"]
    assert s.saga.executar(p) == "requer_intervencao"
    assert s.banco.situacao(pid)[1] == "PAGAMENTO_INDETERMINADO"
    assert pid in s.estoque.reservas and pid in s.pagamento.autorizacoes
    assert not s.banco.pendentes_outbox()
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


@pytest.mark.parametrize("falha_estorno", [False, True])
def test_falha_local_apos_autorizacao(s, falha_estorno):
    s.banco.con.execute("""CREATE TRIGGER falhar BEFORE INSERT ON outbox
                           BEGIN SELECT RAISE(ABORT, 'falha simulada'); END""")
    if falha_estorno:
        s.pagamento.modo = "falhar_estorno"
    p = pedido()
    pid = p["pedido_id"]
    assert s.saga.executar(p) == ("requer_intervencao" if falha_estorno else "cancelado")
    assert (pid in s.pagamento.autorizacoes) == falha_estorno
    assert (pid in s.estoque.reservas) == falha_estorno
    assert not s.banco.pendentes_outbox()


def test_disputa_pela_ultima_unidade(s):
    from concurrent.futures import ThreadPoolExecutor
    item = [{"sku": "FONE-0099", "quantidade": 1, "preco_unitario": "199.00"}]
    pedidos = [pedido(itens=item, valor="199.00") for _ in range(1000)]
    with ThreadPoolExecutor(max_workers=16) as executor:
        resultados = list(executor.map(s.saga.executar, pedidos))
    assert resultados.count("confirmado") == 1
    assert resultados.count("cancelado") == 999
    assert s.estoque.saldo["FONE-0099"] == 0 and len(s.estoque.reservas) == 1
    assert s.pagamento.chamadas == 1 and len(s.banco.pendentes_outbox()) == 1


def test_falha_no_efeito_reverte_inbox_e_permite_reentrega(s, monkeypatch):
    s.saga.executar(pedido())
    s.relay.publicar_pendentes()

    def falha(evento):
        raise RuntimeError("falha fiscal simulada")

    with monkeypatch.context() as m:
        m.setattr(s.fiscal, "efeito", falha)
        with pytest.raises(RuntimeError):
            s.fiscal.processar_fila()
    assert not s.fiscal.db.in_transaction
    assert s.fiscal.db.execute("SELECT COUNT(*) FROM inbox").fetchone()[0] == 0
    s.fiscal.processar_fila()
    assert len(s.fiscal.notas()) == 1


@pytest.mark.parametrize("campo", ["evento_id", "ocorrido_em"])
def test_formato_invalido_vai_para_dlq(s, campo):
    s.saga.executar(pedido())
    evento = json.loads(s.banco.pendentes_outbox()[0][2])
    evento[campo] = "invalido"
    s.mensageria.publicar(json.dumps(evento))
    s.fiscal.processar_fila()
    assert not s.fiscal.notas()
    assert len(s.mensageria.mensagens_na_dlq(s.fiscal.fila)) == 1


def test_nova_publicacao_do_mesmo_pedido_nao_duplica_nota(s):
    import uuid
    s.saga.executar(pedido())
    evento = json.loads(s.banco.pendentes_outbox()[0][2])
    s.relay.publicar_pendentes()
    evento["evento_id"] = str(uuid.uuid4())
    s.mensageria.publicar(json.dumps(evento))
    s.fiscal.processar_fila()
    assert len(s.fiscal.notas()) == 1
