# Evidência · POC 2 · Fechamento de pedido

Execução em 18/12/2026 no Windows, com Python 3.13.17. Os trechos abaixo vêm de `python verificar.py` na raiz do [projeto na versão testada](https://github.com/Marcusvajr/loja-aurora-arquitetura/commit/c3a9a6caeb28f54acbf3937c5e0529fd681852e0). Os horários, identificadores e tempos de execução podem variar.

Os 16 testes passaram. O fluxo integrado usa as POCs 1 e 2. Dois cliques e duas publicações do mesmo evento resultaram em uma autorização, uma nota fiscal e um aviso. O pagamento é simulado e o Moto substitui os serviços SNS e SQS.

## O que a evidência mostra

| Exigência do enunciado | Onde aparece |
| --- | --- |
| Pagamento recusado com estoque liberado | Cenário 2: saldo de LIQ-0001 volta de 2 para 4 |
| Disjuntor aberto | Cenário 3: depois de 3 falhas o disjuntor abre e os pedidos seguintes não chamam o provedor (0 chamadas); depois de 1 s passa para meio aberto e fecha com sucesso |
| Compensação em `requer_intervencao` | Cenário 4: a liberação do estoque falha 3 vezes e o pedido fica em `requer_intervencao` com alerta no log |
| Mensagem repetida com uma só nota fiscal | Cenário 5: o evento é publicado duas vezes e o consumidor fiscal registra `duplicada_ignorada` na segunda |
| Mensagem inválida na DLQ | Cenário 6: a mensagem falha na validação do contrato em 3 recebimentos e vai para `aurora-fiscal-pedido-confirmado-dlq` |

## Testes automatizados

```text
$ python -m pytest -v --no-header
============================= test session starts =============================
collecting ... collected 16 items

tests/test_fechamento.py::test_caminho_feliz_emite_uma_nota PASSED       [  6%]
tests/test_fechamento.py::test_pagamento_recusado_libera_estoque PASSED  [ 12%]
tests/test_fechamento.py::test_estoque_insuficiente_cancela_sem_chamar_pagamento PASSED [ 18%]
tests/test_fechamento.py::test_disjuntor_abre_e_falha_rapido_depois_fecha PASSED [ 25%]
tests/test_fechamento.py::test_prazo_esgotado_conta_como_falha PASSED    [ 31%]
tests/test_fechamento.py::test_compensacao_falha_vai_para_requer_intervencao PASSED [ 37%]
tests/test_fechamento.py::test_evento_repetido_gera_uma_so_nota PASSED   [ 43%]
tests/test_fechamento.py::test_mensagem_invalida_vai_para_dlq PASSED     [ 50%]
tests/test_fechamento.py::test_evento_publicado_cumpre_contrato PASSED   [ 56%]
tests/test_fechamento.py::test_falha_local_apos_autorizacao[False] PASSED [ 62%]
tests/test_fechamento.py::test_falha_local_apos_autorizacao[True] PASSED [ 68%]
tests/test_fechamento.py::test_disputa_pela_ultima_unidade PASSED        [ 75%]
tests/test_fechamento.py::test_falha_no_efeito_reverte_inbox_e_permite_reentrega PASSED [ 81%]
tests/test_fechamento.py::test_formato_invalido_vai_para_dlq[evento_id] PASSED [ 87%]
tests/test_fechamento.py::test_formato_invalido_vai_para_dlq[ocorrido_em] PASSED [ 93%]
tests/test_fechamento.py::test_nova_publicacao_do_mesmo_pedido_nao_duplica_nota PASSED [100%]

============================= 16 passed in 10.13s =============================
```

## Demonstração

```text
$ python demo.py

==============================================================================
1. Caminho feliz: estoque reservado, pagamento autorizado, evento publicado, NF emitida
==============================================================================
{"servico": "estoque", "evento": "reservado", "pedido_id": "PED-0000000001", "saldo": {"LIQ-0001": 4, "PAN-0420": 10, "FONE-0099": 1}}
{"servico": "saga", "evento": "pedido_confirmado", "pedido_id": "PED-0000000001", "correlation_id": "demo-feliz-01", "evento_id": "00d8351c-ad49-4444-af18-f14b8fa2f54d"}
--> pedido PED-0000000001: situacao=confirmado motivo=None
    passo reservar_estoque             ok
    passo autorizar_pagamento          ok (AUT-687EAF)
    passo confirmar_pedido             ok (evento 00d8351c-ad49-4444-af18-f14b8fa2f54d no outbox)
{"servico": "relay-outbox", "evento": "publicado", "evento_id": "00d8351c-ad49-4444-af18-f14b8fa2f54d", "topico": "aurora.pedidos.pedido-confirmado.v1", "correlation_id": "demo-feliz-01"}
{"servico": "fiscal", "evento": "nota_emitida", "numero": "NF-00156762", "pedido_id": "PED-0000000001", "correlation_id": "demo-feliz-01"}
{"servico": "notificacoes", "evento": "push_enviado", "pedido_id": "PED-0000000001", "correlation_id": "demo-feliz-01"}
--> notas do pedido: [('NF-00156762', 'PED-0000000001', '349.90')]

==============================================================================
2. Pagamento recusado: a compensação libera o estoque
==============================================================================
--> saldo LIQ-0001 antes: 4
{"servico": "estoque", "evento": "reservado", "pedido_id": "PED-0000000002", "saldo": {"LIQ-0001": 2, "PAN-0420": 10, "FONE-0099": 1}}
{"servico": "estoque", "evento": "liberado", "pedido_id": "PED-0000000002", "saldo": {"LIQ-0001": 4, "PAN-0420": 10, "FONE-0099": 1}}
{"servico": "saga", "evento": "pedido_cancelado", "pedido_id": "PED-0000000002", "correlation_id": "corr-PED-0000000002", "motivo": "PAGAMENTO_RECUSADO"}
--> pedido PED-0000000002: situacao=cancelado motivo=PAGAMENTO_RECUSADO
    passo reservar_estoque             ok
    passo autorizar_pagamento          recusado
    passo compensar_liberar_estoque    ok
--> saldo LIQ-0001 depois: 4 (igual ao de antes: estoque liberado)

==============================================================================
3. Provedor de pagamento fora do ar: novas tentativas e disjuntor aberto
==============================================================================
{"servico": "estoque", "evento": "reservado", "pedido_id": "PED-0000000003", "saldo": {"LIQ-0001": 3, "PAN-0420": 10, "FONE-0099": 1}}
{"servico": "resiliencia", "evento": "nova_tentativa", "chamada": "pagamento.autorizar", "tentativa": 1, "erro": "provedor de pagamento respondeu 503", "espera_s": 0.05}
{"servico": "resiliencia", "evento": "nova_tentativa", "chamada": "pagamento.autorizar", "tentativa": 2, "erro": "provedor de pagamento respondeu 503", "espera_s": 0.1}
{"servico": "resiliencia", "evento": "disjuntor", "nome": "provedor-pagamento", "de": "fechado", "para": "aberto", "falhas": 3}
{"servico": "estoque", "evento": "liberado", "pedido_id": "PED-0000000003", "saldo": {"LIQ-0001": 4, "PAN-0420": 10, "FONE-0099": 1}}
{"servico": "saga", "evento": "pedido_cancelado", "pedido_id": "PED-0000000003", "correlation_id": "corr-PED-0000000003", "motivo": "PAGAMENTO_INDISPONIVEL"}
--> pedido 1: ('cancelado', 'PAGAMENTO_INDISPONIVEL')  chamadas ao provedor neste pedido: 3  disjuntor: aberto
{"servico": "estoque", "evento": "reservado", "pedido_id": "PED-0000000004", "saldo": {"LIQ-0001": 3, "PAN-0420": 10, "FONE-0099": 1}}
{"servico": "estoque", "evento": "liberado", "pedido_id": "PED-0000000004", "saldo": {"LIQ-0001": 4, "PAN-0420": 10, "FONE-0099": 1}}
{"servico": "saga", "evento": "pedido_cancelado", "pedido_id": "PED-0000000004", "correlation_id": "corr-PED-0000000004", "motivo": "PAGAMENTO_INDISPONIVEL"}
--> pedido 2: ('cancelado', 'PAGAMENTO_INDISPONIVEL')  chamadas ao provedor neste pedido: 0  disjuntor: aberto
{"servico": "estoque", "evento": "reservado", "pedido_id": "PED-0000000005", "saldo": {"LIQ-0001": 3, "PAN-0420": 10, "FONE-0099": 1}}
{"servico": "estoque", "evento": "liberado", "pedido_id": "PED-0000000005", "saldo": {"LIQ-0001": 4, "PAN-0420": 10, "FONE-0099": 1}}
{"servico": "saga", "evento": "pedido_cancelado", "pedido_id": "PED-0000000005", "correlation_id": "corr-PED-0000000005", "motivo": "PAGAMENTO_INDISPONIVEL"}
--> pedido 3: ('cancelado', 'PAGAMENTO_INDISPONIVEL')  chamadas ao provedor neste pedido: 0  disjuntor: aberto
--> com o disjuntor aberto o pedido 2 e o 3 falham rápido, sem chamar o provedor de novo
--> o provedor volta; depois de 1 s o disjuntor deixa passar uma chamada de teste (meio aberto)
{"servico": "estoque", "evento": "reservado", "pedido_id": "PED-0000000006", "saldo": {"LIQ-0001": 3, "PAN-0420": 10, "FONE-0099": 1}}
{"servico": "resiliencia", "evento": "disjuntor", "nome": "provedor-pagamento", "de": "aberto", "para": "meio_aberto", "falhas": 3}
{"servico": "resiliencia", "evento": "disjuntor", "nome": "provedor-pagamento", "de": "meio_aberto", "para": "fechado", "falhas": 3}
{"servico": "saga", "evento": "pedido_confirmado", "pedido_id": "PED-0000000006", "correlation_id": "corr-PED-0000000006", "evento_id": "42bcf211-1ad5-4fe3-8ada-8ad17f5c49b8"}
--> pedido 4: ('confirmado', None)  disjuntor: fechado
{"servico": "relay-outbox", "evento": "publicado", "evento_id": "42bcf211-1ad5-4fe3-8ada-8ad17f5c49b8", "topico": "aurora.pedidos.pedido-confirmado.v1", "correlation_id": "corr-PED-0000000006"}
{"servico": "fiscal", "evento": "nota_emitida", "numero": "NF-85134480", "pedido_id": "PED-0000000006", "correlation_id": "corr-PED-0000000006"}
{"servico": "notificacoes", "evento": "push_enviado", "pedido_id": "PED-0000000006", "correlation_id": "corr-PED-0000000006"}

==============================================================================
4. Pagamento recusado E estoque fora do ar: compensação falha -> requer_intervencao
==============================================================================
{"servico": "estoque", "evento": "reservado", "pedido_id": "PED-0000000007", "saldo": {"LIQ-0001": 3, "PAN-0420": 10, "FONE-0099": 0}}
{"servico": "resiliencia", "evento": "nova_tentativa", "chamada": "estoque.liberar", "tentativa": 1, "erro": "serviço de estoque indisponível", "espera_s": 0.05}
{"servico": "resiliencia", "evento": "nova_tentativa", "chamada": "estoque.liberar", "tentativa": 2, "erro": "serviço de estoque indisponível", "espera_s": 0.1}
{"servico": "saga", "evento": "ALERTA_requer_intervencao", "pedido_id": "PED-0000000007", "correlation_id": "corr-PED-0000000007", "motivo": "PAGAMENTO_RECUSADO"}
{"servico": "saga", "evento": "pedido_requer_intervencao", "pedido_id": "PED-0000000007", "correlation_id": "corr-PED-0000000007", "motivo": "PAGAMENTO_RECUSADO; COMPENSACAO_FALHOU"}
--> pedido PED-0000000007: situacao=requer_intervencao motivo=PAGAMENTO_RECUSADO; COMPENSACAO_FALHOU
    passo reservar_estoque             ok
    passo autorizar_pagamento          recusado
    passo compensar_liberar_estoque    falhou após 3 tentativas: serviço de estoque indisponível
--> reserva pendente para conferência manual: [('FONE-0099', 1)]

==============================================================================
5. Mensagem repetida: o relay cai depois de publicar e republica -> uma só NF
==============================================================================
{"servico": "estoque", "evento": "reservado", "pedido_id": "PED-0000000008", "saldo": {"LIQ-0001": 2, "PAN-0420": 10, "FONE-0099": 0}}
{"servico": "saga", "evento": "pedido_confirmado", "pedido_id": "PED-0000000008", "correlation_id": "demo-repetida-01", "evento_id": "f17b6f6f-65a5-4230-b3ed-8ff70fbfea74"}
{"servico": "relay-outbox", "evento": "publicado", "evento_id": "f17b6f6f-65a5-4230-b3ed-8ff70fbfea74", "topico": "aurora.pedidos.pedido-confirmado.v1", "correlation_id": "demo-repetida-01"}
{"servico": "relay-outbox", "evento": "queda_simulada_antes_de_marcar", "evento_id": "f17b6f6f-65a5-4230-b3ed-8ff70fbfea74"}
{"servico": "relay-outbox", "evento": "publicado", "evento_id": "f17b6f6f-65a5-4230-b3ed-8ff70fbfea74", "topico": "aurora.pedidos.pedido-confirmado.v1", "correlation_id": "demo-repetida-01"}
{"servico": "fiscal", "evento": "nota_emitida", "numero": "NF-21889683", "pedido_id": "PED-0000000008", "correlation_id": "demo-repetida-01"}
{"servico": "fiscal", "evento": "duplicada_ignorada", "evento_id": "f17b6f6f-65a5-4230-b3ed-8ff70fbfea74", "pedido_id": "PED-0000000008", "correlation_id": "demo-repetida-01"}
{"servico": "notificacoes", "evento": "push_enviado", "pedido_id": "PED-0000000008", "correlation_id": "demo-repetida-01"}
{"servico": "notificacoes", "evento": "duplicada_ignorada", "evento_id": "f17b6f6f-65a5-4230-b3ed-8ff70fbfea74", "pedido_id": "PED-0000000008", "correlation_id": "demo-repetida-01"}
--> notas emitidas para PED-0000000008: 1

==============================================================================
6. Mensagem inválida: 3 recebimentos e a mensagem vai para a DLQ
==============================================================================
{"servico": "fiscal", "evento": "mensagem_invalida", "recebimento": "1", "erro": "campo inválido em $"}
{"servico": "fiscal", "evento": "mensagem_invalida", "recebimento": "2", "erro": "campo inválido em $"}
{"servico": "fiscal", "evento": "mensagem_invalida", "recebimento": "3", "erro": "campo inválido em $"}
--> mensagens na DLQ do fiscal: 1
    {"evento_id": "nao-e-uuid", "tipo": "PedidoConfirmado", "versao": 1, "dados": {"pedido_id": "PED-X"}}
--> total de notas emitidas na demonstração: 3 | push enviados: 3
```

## Fluxo integrado com a POC 1

Execute este comando na raiz do repositório.

```text
$ python fluxo_integrado.py
{"servico": "api-pedidos", "evento": "pedido_criado", "correlation_id": "aurora-integracao", "pedido_id": "PED-20EFFBDA0E", "valor_total": "349.90"}
{"servico": "api-pedidos", "evento": "http", "correlation_id": "aurora-integracao", "metodo": "POST", "caminho": "/v1/pedidos", "status": 201}
{"servico": "gateway", "evento": "encaminhado", "correlation_id": "aurora-integracao", "metodo": "POST", "caminho": "/v1/pedidos", "status": 201, "latencia_ms": 5.1}
{"servico": "api-pedidos", "evento": "pedido_repetido", "correlation_id": "aurora-integracao", "pedido_id": "PED-20EFFBDA0E"}
{"servico": "api-pedidos", "evento": "http", "correlation_id": "aurora-integracao", "metodo": "POST", "caminho": "/v1/pedidos", "status": 200}
{"servico": "gateway", "evento": "encaminhado", "correlation_id": "aurora-integracao", "metodo": "POST", "caminho": "/v1/pedidos", "status": 200, "latencia_ms": 3.0}
{"servico": "estoque", "evento": "reservado", "pedido_id": "PED-20EFFBDA0E", "saldo": {"LIQ-0001": 4, "PAN-0420": 10, "FONE-0099": 1}}
{"servico": "saga", "evento": "pedido_confirmado", "pedido_id": "PED-20EFFBDA0E", "correlation_id": "aurora-integracao", "evento_id": "b28bd491-f406-4209-b368-bd4f8cf03306"}
{"servico": "relay-outbox", "evento": "publicado", "evento_id": "b28bd491-f406-4209-b368-bd4f8cf03306", "topico": "aurora.pedidos.pedido-confirmado.v1", "correlation_id": "aurora-integracao"}
{"servico": "relay-outbox", "evento": "queda_simulada_antes_de_marcar", "evento_id": "b28bd491-f406-4209-b368-bd4f8cf03306"}
{"servico": "relay-outbox", "evento": "publicado", "evento_id": "b28bd491-f406-4209-b368-bd4f8cf03306", "topico": "aurora.pedidos.pedido-confirmado.v1", "correlation_id": "aurora-integracao"}
{"servico": "fiscal", "evento": "nota_emitida", "numero": "NF-30886494", "pedido_id": "PED-20EFFBDA0E", "correlation_id": "aurora-integracao"}
{"servico": "fiscal", "evento": "duplicada_ignorada", "evento_id": "b28bd491-f406-4209-b368-bd4f8cf03306", "pedido_id": "PED-20EFFBDA0E", "correlation_id": "aurora-integracao"}
{"servico": "notificacoes", "evento": "push_enviado", "pedido_id": "PED-20EFFBDA0E", "correlation_id": "aurora-integracao"}
{"servico": "notificacoes", "evento": "duplicada_ignorada", "evento_id": "b28bd491-f406-4209-b368-bd4f8cf03306", "pedido_id": "PED-20EFFBDA0E", "correlation_id": "aurora-integracao"}
PED-20EFFBDA0E | 2 cliques | 1 autorização | 2 publicações | 1 nota de R$ 349.90 | 1 aviso
```
