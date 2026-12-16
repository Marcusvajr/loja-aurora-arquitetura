# Evidência · POC 2 · Fechamento de pedido

Execução em 15/12/2026 com Python 3.13.18. Saídas copiadas do terminal, sem edição.

## 1. Testes automatizados

```text
$ python -m pytest -v -p no:warnings
============================= test session starts ==============================
platform linux -- Python 3.13.18, pytest-9.2.0, pluggy-1.7.0 -- /tmp/venv/pi/bin/python
collecting ... collected 9 items

tests/test_fechamento.py::test_caminho_feliz_emite_uma_nota PASSED       [ 11%]
tests/test_fechamento.py::test_pagamento_recusado_libera_estoque PASSED  [ 22%]
tests/test_fechamento.py::test_estoque_insuficiente_cancela_sem_chamar_pagamento PASSED [ 33%]
tests/test_fechamento.py::test_disjuntor_abre_e_falha_rapido_depois_fecha PASSED [ 44%]
tests/test_fechamento.py::test_prazo_esgotado_conta_como_falha PASSED    [ 55%]
tests/test_fechamento.py::test_compensacao_falha_vai_para_requer_intervencao PASSED [ 66%]
tests/test_fechamento.py::test_evento_repetido_gera_uma_so_nota PASSED   [ 77%]
tests/test_fechamento.py::test_mensagem_invalida_vai_para_dlq PASSED     [ 88%]
tests/test_fechamento.py::test_evento_publicado_cumpre_contrato PASSED   [100%]

============================== 9 passed in 3.40s ===============================
```

## 2. Demonstração

```text
$ python demo.py

==============================================================================
1. Caminho feliz: estoque reservado, pagamento autorizado, evento publicado, NF emitida
==============================================================================
{"servico": "estoque", "evento": "reservado", "pedido_id": "PED-0000000001", "saldo": {"LIQ-0001": 4, "PAN-0420": 10, "FONE-0099": 1}}
{"servico": "saga", "evento": "pedido_confirmado", "pedido_id": "PED-0000000001", "correlation_id": "demo-feliz-01", "evento_id": "dd8762d8-0f75-4726-91b4-d6a8c638768c"}
--> pedido PED-0000000001: situacao=confirmado motivo=None
    passo reservar_estoque             ok
    passo autorizar_pagamento          ok (AUT-67B539)
    passo confirmar_pedido             ok (evento dd8762d8-0f75-4726-91b4-d6a8c638768c no outbox)
{"servico": "relay-outbox", "evento": "publicado", "evento_id": "dd8762d8-0f75-4726-91b4-d6a8c638768c", "topico": "aurora.pedidos.pedido-confirmado.v1"}
{"servico": "fiscal", "evento": "nota_emitida", "numero": "NF-44139277", "pedido_id": "PED-0000000001", "correlation_id": "demo-feliz-01"}
{"servico": "notificacoes", "evento": "push_enviado", "pedido_id": "PED-0000000001", "correlation_id": "demo-feliz-01"}
--> notas do pedido: [('NF-44139277', 'PED-0000000001', '349.90')]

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
{"servico": "saga", "evento": "pedido_confirmado", "pedido_id": "PED-0000000006", "correlation_id": "corr-PED-0000000006", "evento_id": "37f9f970-5d21-447e-9d4f-95382830a02d"}
--> pedido 4: ('confirmado', None)  disjuntor: fechado
{"servico": "relay-outbox", "evento": "publicado", "evento_id": "37f9f970-5d21-447e-9d4f-95382830a02d", "topico": "aurora.pedidos.pedido-confirmado.v1"}
{"servico": "fiscal", "evento": "nota_emitida", "numero": "NF-81970408", "pedido_id": "PED-0000000006", "correlation_id": "corr-PED-0000000006"}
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
{"servico": "saga", "evento": "pedido_confirmado", "pedido_id": "PED-0000000008", "correlation_id": "demo-repetida-01", "evento_id": "d3a14e79-c3e0-4064-82ec-daa699f3c273"}
{"servico": "relay-outbox", "evento": "publicado", "evento_id": "d3a14e79-c3e0-4064-82ec-daa699f3c273", "topico": "aurora.pedidos.pedido-confirmado.v1"}
{"servico": "relay-outbox", "evento": "queda_simulada_antes_de_marcar", "evento_id": "d3a14e79-c3e0-4064-82ec-daa699f3c273"}
{"servico": "relay-outbox", "evento": "publicado", "evento_id": "d3a14e79-c3e0-4064-82ec-daa699f3c273", "topico": "aurora.pedidos.pedido-confirmado.v1"}
{"servico": "fiscal", "evento": "nota_emitida", "numero": "NF-40666249", "pedido_id": "PED-0000000008", "correlation_id": "demo-repetida-01"}
{"servico": "fiscal", "evento": "duplicada_ignorada", "evento_id": "d3a14e79-c3e0-4064-82ec-daa699f3c273", "pedido_id": "PED-0000000008", "correlation_id": "demo-repetida-01"}
{"servico": "notificacoes", "evento": "push_enviado", "pedido_id": "PED-0000000008", "correlation_id": "demo-repetida-01"}
{"servico": "notificacoes", "evento": "duplicada_ignorada", "evento_id": "d3a14e79-c3e0-4064-82ec-daa699f3c273", "pedido_id": "PED-0000000008", "correlation_id": "demo-repetida-01"}
--> notas emitidas para PED-0000000008: 1

==============================================================================
6. Mensagem inválida: 3 recebimentos e a mensagem vai para a DLQ
==============================================================================
{"servico": "fiscal", "evento": "mensagem_invalida", "recebimento": "1", "erro": "'ocorrido_em' is a required property"}
{"servico": "fiscal", "evento": "mensagem_invalida", "recebimento": "2", "erro": "'ocorrido_em' is a required property"}
{"servico": "fiscal", "evento": "mensagem_invalida", "recebimento": "3", "erro": "'ocorrido_em' is a required property"}
--> mensagens na DLQ do fiscal: 1
    {"evento_id": "nao-e-uuid", "tipo": "PedidoConfirmado", "versao": 1, "dados": {"pedido_id": "PED-X"}}
--> total de notas emitidas na demonstração: 3 | push enviados: 3
```

## O que a evidência mostra

| Exigência do enunciado | Onde aparece |
| --- | --- |
| Pagamento recusado com estoque liberado | Cenário 2: saldo de LIQ-0001 volta de 2 para 4 |
| Disjuntor aberto | Cenário 3: depois de 3 falhas o disjuntor abre e os pedidos seguintes não chamam o provedor (0 chamadas); depois de 1 s passa para meio aberto e fecha com sucesso |
| Compensação em `requer_intervencao` | Cenário 4: a liberação do estoque falha 3 vezes e o pedido fica em `requer_intervencao` com alerta no log |
| Mensagem repetida com uma só nota fiscal | Cenário 5: o evento é publicado duas vezes e o consumidor fiscal registra `duplicada_ignorada` na segunda |
| Mensagem inválida na DLQ | Cenário 6: a mensagem falha na validação do contrato em 3 recebimentos e vai para `aurora-fiscal-pedido-confirmado-dlq` |
