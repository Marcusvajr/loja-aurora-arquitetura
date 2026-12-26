import json
import time
from decimal import Decimal

import pytest
from moto import mock_aws

from fechamento.montagem import montar, pedido
from fechamento.resiliencia import FalhaTransitoria, PrazoEsgotado
from fechamento.servicos_simulados import PagamentoRecusado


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
    assert not s.banco.pendentes_outbox()


def test_recusa_apos_resposta_perdida_preserva_reserva(s, monkeypatch):
    p = pedido()
    pid = p["pedido_id"]
    autorizar = s.pagamento.autorizar

    def resposta_inconsistente(pedido_id, valor):
        if pedido_id not in s.pagamento.autorizacoes:
            autorizar(pedido_id, valor)
            raise PrazoEsgotado("resposta da primeira autorização perdida")
        raise PagamentoRecusado("recusa na nova tentativa")

    monkeypatch.setattr(s.pagamento, "autorizar", resposta_inconsistente)
    assert s.saga.executar(p) == "requer_intervencao"
    assert s.banco.situacao(pid)[1] == "PAGAMENTO_INDETERMINADO"
    assert pid in s.estoque.reservas and pid in s.pagamento.autorizacoes
    assert not s.banco.pendentes_outbox()


def test_reserva_sem_resposta_nao_inicia_pagamento(s, monkeypatch):
    p = pedido()
    pid = p["pedido_id"]
    reservar = s.estoque.reservar
    tentativas = []

    def reservar_sem_resposta(pedido_id, itens):
        tentativas.append(pedido_id)
        reservar(pedido_id, itens)
        raise FalhaTransitoria("resposta do estoque perdida")

    monkeypatch.setattr(s.estoque, "reservar", reservar_sem_resposta)
    assert s.saga.executar(p) == "requer_intervencao"
    assert tentativas == [pid] * 3
    assert s.banco.situacao(pid)[1] == "RESERVA_INDETERMINADA"
    assert s.estoque.saldo["LIQ-0001"] == 4 and pid in s.estoque.reservas
    assert s.pagamento.chamadas == 0 and not s.banco.pendentes_outbox()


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


def test_recusa_na_recuperacao_fecha_disjuntor_sem_aprovar_pagamento(s):
    disjuntor = s.saga.disjuntor
    s.pagamento.modo = "fora_do_ar"
    s.saga.executar(pedido())
    assert disjuntor.estado == "aberto"

    # Permite a chamada de teste sem esperar pelo relógio.
    disjuntor.tempo_aberto_s = 0
    s.pagamento.modo = "recusar"
    p = pedido()
    chamadas = s.pagamento.chamadas
    assert s.saga.executar(p) == "cancelado"
    assert s.pagamento.chamadas == chamadas + 1
    assert s.banco.situacao(p["pedido_id"])[1] == "PAGAMENTO_RECUSADO"
    assert p["pedido_id"] not in s.estoque.reservas
    assert not s.pagamento.autorizacoes and not s.banco.pendentes_outbox()
    assert (disjuntor.estado, disjuntor.falhas) == ("fechado", 0)

    s.pagamento.modo = "fora_do_ar"
    with pytest.raises(FalhaTransitoria):
        disjuntor.chamar(lambda: s.pagamento.autorizar("PED-ABCDEF0123", Decimal("100.00")))
    assert (disjuntor.estado, disjuntor.falhas) == ("fechado", 1)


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


def test_nova_publicacao_do_mesmo_pedido_nao_duplica_nota_nem_aviso(s):
    import uuid
    p = pedido()
    s.saga.executar(p)
    evento = json.loads(s.banco.pendentes_outbox()[0][2])
    s.relay.publicar_pendentes()
    evento["evento_id"] = str(uuid.uuid4())
    s.mensageria.publicar(json.dumps(evento))
    s.fiscal.processar_fila()
    s.notificacao.processar_fila()
    assert len(s.fiscal.notas()) == 1
    assert s.notificacao.enviadas() == [(p["pedido_id"], "push")]


def test_queda_apos_gravar_aviso_antes_de_excluir_mensagem(s, monkeypatch):
    p = pedido()
    s.saga.executar(p)
    s.relay.publicar_pendentes()

    def falha_ao_excluir(**kwargs):
        raise ConnectionError("falha simulada antes de excluir a mensagem")

    with monkeypatch.context() as m:
        m.setattr(s.mensageria.sqs, "delete_message", falha_ao_excluir)
        with pytest.raises(ConnectionError):
            s.notificacao.processar_fila()
    assert s.notificacao.enviadas() == [(p["pedido_id"], "push")]
    with monkeypatch.context() as m:
        def efeito_duplicado(evento):
            pytest.fail("A inbox deveria impedir uma segunda chamada ao efeito")

        m.setattr(s.notificacao, "efeito", efeito_duplicado)
        s.notificacao.processar_fila()
    assert s.notificacao.enviadas() == [(p["pedido_id"], "push")]
    fila = s.mensageria.filas[s.notificacao.fila]
    assert not s.mensageria.sqs.receive_message(QueueUrl=fila).get("Messages")


def test_falha_fiscal_isolada_e_reprocessamento_da_dlq(s, monkeypatch):
    p = pedido()
    s.saga.executar(p)
    evento_id, _, corpo = s.banco.pendentes_outbox()[0]
    s.relay.publicar_pendentes()

    def fiscal_indisponivel(evento):
        raise RuntimeError("emissor fiscal indisponível")

    with monkeypatch.context() as m:
        m.setattr(s.fiscal, "efeito", fiscal_indisponivel)
        for _ in range(3):
            with pytest.raises(RuntimeError, match="emissor fiscal"):
                s.fiscal.processar_fila()
    s.fiscal.processar_fila()  # O Moto avalia o limite na leitura seguinte.
    s.notificacao.processar_fila()
    assert s.banco.situacao(p["pedido_id"]) == ("confirmado", None)
    assert not s.fiscal.notas()
    assert s.notificacao.enviadas() == [(p["pedido_id"], "push")]
    assert not s.mensageria.mensagens_na_dlq(s.notificacao.fila)

    # Reenvio manual só para o Fiscal, preservando o evento original.
    sqs = s.mensageria.sqs
    dlq = s.mensageria.dlqs[s.fiscal.fila]
    fila = s.mensageria.filas[s.fiscal.fila]
    mensagem, = sqs.receive_message(QueueUrl=dlq)["Messages"]
    assert mensagem["Body"] == corpo
    sqs.send_message(QueueUrl=fila, MessageBody=mensagem["Body"])
    sqs.delete_message(QueueUrl=dlq, ReceiptHandle=mensagem["ReceiptHandle"])
    s.fiscal.processar_fila()
    assert len(s.fiscal.notas(p["pedido_id"])) == 1
    assert s.fiscal.db.execute("SELECT evento_id FROM inbox").fetchall() == [(evento_id,)]
    assert not sqs.receive_message(QueueUrl=s.mensageria.filas[s.notificacao.fila]).get("Messages")
    assert s.pagamento.chamadas == 1
