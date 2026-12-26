"""Demonstração dos cenários exigidos pela POC 2. Rode com: python demo.py"""
import json
import time
import uuid

from moto import mock_aws

from fechamento.montagem import montar, pedido


def titulo(t):
    print(f"\n{'=' * 78}\n{t}\n{'=' * 78}")


def historico(s, pid):
    sit, motivo = s.banco.situacao(pid)
    print(f"--> pedido {pid}: situacao={sit} motivo={motivo}")
    for passo, res in s.banco.historico(pid):
        print(f"    passo {passo:<28} {res}")


with mock_aws():
    s = montar(tempo_aberto_s=1.0)

    titulo("1. Caminho feliz: estoque reservado, pagamento autorizado, evento publicado, NF emitida")
    p = pedido(cid="demo-feliz-01")
    s.saga.executar(p)
    historico(s, p["pedido_id"])
    s.relay.publicar_pendentes()
    s.fiscal.processar_fila(); s.notificacao.processar_fila()
    print(f"--> notas do pedido: {s.fiscal.notas(p['pedido_id'])}")

    titulo("2. Pagamento recusado: a compensação libera o estoque")
    s.pagamento.modo = "recusar"
    print(f"--> saldo LIQ-0001 antes: {s.estoque.saldo['LIQ-0001']}")
    p = pedido(itens=[{"sku": "LIQ-0001", "quantidade": 2, "preco_unitario": "349.90"}], valor="699.80")
    s.saga.executar(p)
    historico(s, p["pedido_id"])
    print(f"--> saldo LIQ-0001 depois: {s.estoque.saldo['LIQ-0001']} (igual ao de antes: estoque liberado)")
    s.pagamento.modo = "normal"

    titulo("3. Provedor de pagamento fora do ar: novas tentativas e disjuntor aberto")
    s.pagamento.modo = "fora_do_ar"
    s.pagamento.chamadas = 0
    for n in range(1, 4):
        p = pedido()
        antes = s.pagamento.chamadas
        s.saga.executar(p)
        print(f"--> pedido {n}: {s.banco.situacao(p['pedido_id'])}  chamadas ao provedor neste pedido: {s.pagamento.chamadas - antes}  disjuntor: {s.saga.disjuntor.estado}")
    print("--> com o disjuntor aberto o pedido 2 e o 3 falham rápido, sem chamar o provedor de novo")
    print("--> o provedor volta; depois de 1 s o disjuntor deixa passar uma chamada de teste (meio aberto)")
    s.pagamento.modo = "normal"
    time.sleep(1.1)
    p = pedido()
    s.saga.executar(p)
    print(f"--> pedido 4: {s.banco.situacao(p['pedido_id'])}  disjuntor: {s.saga.disjuntor.estado}")
    s.relay.publicar_pendentes(); s.fiscal.processar_fila(); s.notificacao.processar_fila()

    titulo("4. Pagamento recusado E estoque fora do ar: compensação falha -> requer_intervencao")
    s.pagamento.modo = "recusar"
    s.estoque.falhar_liberacao = True
    p = pedido(itens=[{"sku": "FONE-0099", "quantidade": 1, "preco_unitario": "199.00"}], valor="199.00")
    s.saga.executar(p)
    historico(s, p["pedido_id"])
    print(f"--> reserva pendente para conferência manual: {s.estoque.reservas.get(p['pedido_id'])}")
    s.pagamento.modo, s.estoque.falhar_liberacao = "normal", False

    titulo("5. Mensagem repetida: o relay cai depois de publicar e republica -> uma só NF")
    p = pedido(cid="demo-repetida-01")
    s.saga.executar(p)
    confirmacao = json.loads(s.banco.pendentes_outbox()[0][2])
    s.relay.publicar_pendentes(falhar_antes_de_marcar=True)   # publica e "cai" antes de marcar
    s.relay.publicar_pendentes()                              # ao voltar, publica de novo
    s.fiscal.processar_fila(); s.notificacao.processar_fila()
    print(f"--> notas emitidas para {p['pedido_id']}: {len(s.fiscal.notas(p['pedido_id']))}")

    titulo("5.1. A mesma confirmação chega com outro evento_id")
    confirmacao["evento_id"] = str(uuid.uuid4())
    s.mensageria.publicar(json.dumps(confirmacao))
    s.fiscal.processar_fila()
    s.notificacao.processar_fila()
    pid = p["pedido_id"]
    avisos = s.notificacao.enviadas().count((pid, "push"))
    print(f"--> {pid} | notas: {len(s.fiscal.notas(pid))} | avisos de confirmação: {avisos}")

    titulo("6. Mensagem inválida: 3 recebimentos e a mensagem vai para a DLQ")
    invalida = {"evento_id": "nao-e-uuid", "tipo": "PedidoConfirmado", "versao": 1, "dados": {"pedido_id": "PED-X"}}
    s.mensageria.publicar(json.dumps(invalida))
    s.fiscal.processar_fila()
    dlq = s.mensageria.mensagens_na_dlq("aurora-fiscal-pedido-confirmado")
    print(f"--> mensagens na DLQ do fiscal: {len(dlq)}")
    for corpo in dlq:
        print(f"    {corpo}")
    print(f"--> total de notas emitidas na demonstração: {len(s.fiscal.notas())} | push enviados: {len(s.notificacao.enviadas())}")
