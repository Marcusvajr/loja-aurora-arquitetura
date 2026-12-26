# Evidência · POC 2 · Fechamento de pedido

Execução em 26/12/2026 no Windows, com Python 3.13.17. Os trechos abaixo vêm de `python verificar.py` na raiz do [projeto na versão testada](https://github.com/Marcusvajr/loja-aurora-arquitetura/commit/f03242bab434c41ba8336e41be315af25f932e8c). Os horários, identificadores e tempos de execução podem variar.

Os 20 testes passaram. O fluxo integrado usa as POCs 1 e 2. Dois cliques e duas publicações do mesmo evento resultaram em uma autorização, uma nota fiscal e um aviso. O pagamento é simulado e o Moto substitui os serviços SNS e SQS.

## O que a evidência mostra

| Exigência do enunciado | Onde aparece |
| --- | --- |
| Pagamento recusado com estoque liberado | Cenário 2: saldo de LIQ-0001 volta de 2 para 4 |
| Disjuntor aberto | Cenário 3: depois de 3 falhas o disjuntor abre e os pedidos seguintes não chamam o provedor (0 chamadas); depois de 1 s passa para meio aberto e fecha com sucesso |
| Compensação em `requer_intervencao` | Cenário 4: a liberação do estoque falha 3 vezes e o pedido fica em `requer_intervencao` com alerta no log |
| Mensagem repetida com uma só nota fiscal | Cenário 5: o evento é publicado duas vezes e o consumidor fiscal registra `duplicada_ignorada` na segunda |
| Mensagem inválida na DLQ | Cenário 6: a mensagem falha na validação do contrato em 3 recebimentos e vai para `aurora-fiscal-pedido-confirmado-dlq` |

## Testes de falha e recuperação

- O Estoque reserva e perde a resposta nas três tentativas. O saldo diminui uma única vez e a SAGA não inicia o pagamento.
- O provedor autoriza, perde a resposta e recusa a segunda tentativa. A SAGA mantém a reserva em `requer_intervencao` e não publica a confirmação.
- O consumidor grava o aviso, mas falha antes de excluir a mensagem. A *inbox* impede que a reentrega execute o efeito outra vez. No cenário 5.1, outra chave de evento também resulta em uma nota e um aviso.
- O Fiscal falha três vezes e Notificações continua. O teste reenvia a mensagem da DLQ somente à fila fiscal e confere uma nota e uma única chamada ao pagamento.

Os [testes](tests/test_fechamento.py) usam filas padrão no Moto e bancos em memória. A recuperação manual não mede o serviço de *redrive* da AWS.

## Testes automatizados

```text
$ python -m pytest -v --no-header
============================= test session starts =============================
collecting ... collected 20 items

tests/test_fechamento.py::test_caminho_feliz_emite_uma_nota PASSED       [  5%]
tests/test_fechamento.py::test_pagamento_recusado_libera_estoque PASSED  [ 10%]
tests/test_fechamento.py::test_recusa_apos_resposta_perdida_preserva_reserva PASSED [ 15%]
tests/test_fechamento.py::test_reserva_sem_resposta_nao_inicia_pagamento PASSED [ 20%]
tests/test_fechamento.py::test_estoque_insuficiente_cancela_sem_chamar_pagamento PASSED [ 25%]
tests/test_fechamento.py::test_disjuntor_abre_e_falha_rapido_depois_fecha PASSED [ 30%]
tests/test_fechamento.py::test_prazo_esgotado_conta_como_falha PASSED    [ 35%]
tests/test_fechamento.py::test_compensacao_falha_vai_para_requer_intervencao PASSED [ 40%]
tests/test_fechamento.py::test_evento_repetido_gera_uma_so_nota PASSED   [ 45%]
tests/test_fechamento.py::test_mensagem_invalida_vai_para_dlq PASSED     [ 50%]
tests/test_fechamento.py::test_evento_publicado_cumpre_contrato PASSED   [ 55%]
tests/test_fechamento.py::test_falha_local_apos_autorizacao[False] PASSED [ 60%]
tests/test_fechamento.py::test_falha_local_apos_autorizacao[True] PASSED [ 65%]
tests/test_fechamento.py::test_disputa_pela_ultima_unidade PASSED        [ 70%]
tests/test_fechamento.py::test_falha_no_efeito_reverte_inbox_e_permite_reentrega PASSED [ 75%]
tests/test_fechamento.py::test_formato_invalido_vai_para_dlq[evento_id] PASSED [ 80%]
tests/test_fechamento.py::test_formato_invalido_vai_para_dlq[ocorrido_em] PASSED [ 85%]
tests/test_fechamento.py::test_nova_publicacao_do_mesmo_pedido_nao_duplica_nota_nem_aviso PASSED [ 90%]
tests/test_fechamento.py::test_queda_apos_gravar_aviso_antes_de_excluir_mensagem PASSED [ 95%]
tests/test_fechamento.py::test_falha_fiscal_isolada_e_reprocessamento_da_dlq PASSED [100%]

============================= 20 passed in 13.41s =============================
```

## Demonstração

```text
$ python demo.py
==============================================================================
1. Caminho feliz: estoque reservado, pagamento autorizado, evento publicado, NF emitida
==============================================================================
{"servico": "estoque", "evento": "reservado", "pedido_id": "PED-0000000001", "saldo": {"LIQ-0001": 4, "PAN-0420": 10, "FONE-0099": 1}}
{"servico": "saga", "evento": "pedido_confirmado", "pedido_id": "PED-0000000001", "correlation_id": "demo-feliz-01", "evento_id": "75510eea-6464-4605-b889-edc33ca1f2cd"}
--> pedido PED-0000000001: situacao=confirmado motivo=None
    passo reservar_estoque             ok
    passo autorizar_pagamento          ok (AUT-E32B08)
    passo confirmar_pedido             ok (evento 75510eea-6464-4605-b889-edc33ca1f2cd no outbox)
{"servico": "relay-outbox", "evento": "publicado", "evento_id": "75510eea-6464-4605-b889-edc33ca1f2cd", "topico": "aurora.pedidos.pedido-confirmado.v1", "correlation_id": "demo-feliz-01"}
{"servico": "fiscal", "evento": "nota_emitida", "numero": "NF-35686406", "pedido_id": "PED-0000000001", "correlation_id": "demo-feliz-01"}
{"servico": "notificacoes", "evento": "push_enviado", "pedido_id": "PED-0000000001", "correlation_id": "demo-feliz-01"}
--> notas do pedido: [('NF-35686406', 'PED-0000000001', '349.90')]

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
{"servico": "saga", "evento": "pedido_confirmado", "pedido_id": "PED-0000000006", "correlation_id": "corr-PED-0000000006", "evento_id": "57e98eb3-b3c7-42d3-801f-94ab831d5e9f"}
--> pedido 4: ('confirmado', None)  disjuntor: fechado
{"servico": "relay-outbox", "evento": "publicado", "evento_id": "57e98eb3-b3c7-42d3-801f-94ab831d5e9f", "topico": "aurora.pedidos.pedido-confirmado.v1", "correlation_id": "corr-PED-0000000006"}
{"servico": "fiscal", "evento": "nota_emitida", "numero": "NF-55683166", "pedido_id": "PED-0000000006", "correlation_id": "corr-PED-0000000006"}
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
{"servico": "saga", "evento": "pedido_confirmado", "pedido_id": "PED-0000000008", "correlation_id": "demo-repetida-01", "evento_id": "ea7078ee-0c7e-42d1-b0aa-2569ea952848"}
{"servico": "relay-outbox", "evento": "publicado", "evento_id": "ea7078ee-0c7e-42d1-b0aa-2569ea952848", "topico": "aurora.pedidos.pedido-confirmado.v1", "correlation_id": "demo-repetida-01"}
{"servico": "relay-outbox", "evento": "queda_simulada_antes_de_marcar", "evento_id": "ea7078ee-0c7e-42d1-b0aa-2569ea952848"}
{"servico": "relay-outbox", "evento": "publicado", "evento_id": "ea7078ee-0c7e-42d1-b0aa-2569ea952848", "topico": "aurora.pedidos.pedido-confirmado.v1", "correlation_id": "demo-repetida-01"}
{"servico": "fiscal", "evento": "nota_emitida", "numero": "NF-40531163", "pedido_id": "PED-0000000008", "correlation_id": "demo-repetida-01"}
{"servico": "fiscal", "evento": "duplicada_ignorada", "evento_id": "ea7078ee-0c7e-42d1-b0aa-2569ea952848", "pedido_id": "PED-0000000008", "correlation_id": "demo-repetida-01"}
{"servico": "notificacoes", "evento": "push_enviado", "pedido_id": "PED-0000000008", "correlation_id": "demo-repetida-01"}
{"servico": "notificacoes", "evento": "duplicada_ignorada", "evento_id": "ea7078ee-0c7e-42d1-b0aa-2569ea952848", "pedido_id": "PED-0000000008", "correlation_id": "demo-repetida-01"}
--> notas emitidas para PED-0000000008: 1

==============================================================================
5.1. A mesma confirmação chega com outro evento_id
==============================================================================
--> PED-0000000008 | notas: 1 | avisos de confirmação: 1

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
{"servico": "api-pedidos", "evento": "pedido_criado", "correlation_id": "aurora-integracao", "pedido_id": "PED-D592B39E92", "valor_total": "349.90"}
{"servico": "api-pedidos", "evento": "http", "correlation_id": "aurora-integracao", "metodo": "POST", "caminho": "/v1/pedidos", "status": 201}
{"servico": "gateway", "evento": "encaminhado", "correlation_id": "aurora-integracao", "metodo": "POST", "caminho": "/v1/pedidos", "status": 201, "latencia_ms": 5.4}
{"servico": "api-pedidos", "evento": "pedido_repetido", "correlation_id": "aurora-integracao", "pedido_id": "PED-D592B39E92"}
{"servico": "api-pedidos", "evento": "http", "correlation_id": "aurora-integracao", "metodo": "POST", "caminho": "/v1/pedidos", "status": 200}
{"servico": "gateway", "evento": "encaminhado", "correlation_id": "aurora-integracao", "metodo": "POST", "caminho": "/v1/pedidos", "status": 200, "latencia_ms": 2.9}
{"servico": "estoque", "evento": "reservado", "pedido_id": "PED-D592B39E92", "saldo": {"LIQ-0001": 4, "PAN-0420": 10, "FONE-0099": 1}}
{"servico": "saga", "evento": "pedido_confirmado", "pedido_id": "PED-D592B39E92", "correlation_id": "aurora-integracao", "evento_id": "3ab45a2b-5ed4-48c4-9064-6583afdbd09f"}
{"servico": "relay-outbox", "evento": "publicado", "evento_id": "3ab45a2b-5ed4-48c4-9064-6583afdbd09f", "topico": "aurora.pedidos.pedido-confirmado.v1", "correlation_id": "aurora-integracao"}
{"servico": "relay-outbox", "evento": "queda_simulada_antes_de_marcar", "evento_id": "3ab45a2b-5ed4-48c4-9064-6583afdbd09f"}
{"servico": "relay-outbox", "evento": "publicado", "evento_id": "3ab45a2b-5ed4-48c4-9064-6583afdbd09f", "topico": "aurora.pedidos.pedido-confirmado.v1", "correlation_id": "aurora-integracao"}
{"servico": "fiscal", "evento": "nota_emitida", "numero": "NF-13890527", "pedido_id": "PED-D592B39E92", "correlation_id": "aurora-integracao"}
{"servico": "fiscal", "evento": "duplicada_ignorada", "evento_id": "3ab45a2b-5ed4-48c4-9064-6583afdbd09f", "pedido_id": "PED-D592B39E92", "correlation_id": "aurora-integracao"}
{"servico": "notificacoes", "evento": "push_enviado", "pedido_id": "PED-D592B39E92", "correlation_id": "aurora-integracao"}
{"servico": "notificacoes", "evento": "duplicada_ignorada", "evento_id": "3ab45a2b-5ed4-48c4-9064-6583afdbd09f", "pedido_id": "PED-D592B39E92", "correlation_id": "aurora-integracao"}
PED-D592B39E92 | 2 cliques | 1 autorização | 2 publicações | 1 nota de R$ 349.90 | 1 aviso
```
