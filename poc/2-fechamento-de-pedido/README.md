# POC 2 · Fechamento de pedido

SAGA orquestrada do fechamento de pedido, com estoque e provedor de pagamento simulados, prazo, nova tentativa e disjuntor, padrão *outbox* na publicação de `PedidoConfirmado.v1` e consumidores idempotentes (padrão *inbox*) de nota fiscal e de notificações. O tópico e as filas usam SNS e SQS simulados pelo Moto, a mesma tecnologia escolhida no [ADR-005](../../adr/ADR-005-mensageria.md).

Decisões relacionadas: [Parte 4](../../docs/4-servicos-e-dados.md), [Parte 6](../../docs/6-eventos.md), [ADR-003](../../adr/ADR-003-decomposicao-em-servicos.md), [ADR-005](../../adr/ADR-005-mensageria.md) e o contrato [`pedido-confirmado.yaml`](../../docs/pedido-confirmado.yaml).

## Fluxo

```mermaid
sequenceDiagram
    accTitle: Decisões da SAGA após a reserva de estoque
    accDescr: O orquestrador confirma o pedido e grava o evento juntos. Uma autorização incerta mantém a reserva. Se a gravação falhar, o estorno vem antes da liberação.
    participant S as Pedidos
    participant E as Estoque
    participant P as Pagamento
    participant B as Banco e outbox
    S->>E: Reservar itens
    E-->>S: Reserva confirmada
    S->>P: Autorizar pelo pedido
    alt Autorização confirmada
        S->>B: Gravar pedido e evento na mesma transação
        alt Gravação concluída
            B-->>S: Confirmado e evento pendente de publicação
        else Transação revertida
            S->>P: Estornar autorização
            alt Estorno confirmado
                S->>E: Liberar reserva
            else Estorno sem confirmação
                S->>B: requer_intervencao, manter reserva
            end
        end
    else Resultado ainda desconhecido
        S->>B: requer_intervencao, manter reserva
    else Recusa definitiva ou falha sem autorização
        S->>E: Liberar reserva
    end
    opt Foi preciso liberar a reserva
        alt Saldo devolvido
            S->>B: cancelado
        else Falha após três tentativas
            S->>B: requer_intervencao
        end
    end
```

**Texto alternativo:** o desenho acompanha um pedido com reserva confirmada. Uma recusa definitiva exige a devolução do saldo. Se a confirmação local falhar depois da autorização, a devolução só ocorre após o estorno. Se o resultado do pagamento ou do estorno for incerto, a reserva permanece para conciliação. Uma falha ao liberar o saldo também exige intervenção.

*Figura 1 — Fechamento com reserva confirmada na POC 2. Fonte: projeto Loja Aurora.*

Sem saldo, o fluxo termina antes da autorização. Se a reserva ficar sem confirmação, a SAGA registra a pendência. O [diagrama de estados da Parte 4](../../docs/4-servicos-e-dados.md) inclui essas duas saídas.

Após a confirmação, o [publicador do outbox](fechamento/mensageria.py) envia `PedidoConfirmado.v1` ao SNS. Fiscal e Notificações recebem cópias em filas SQS separadas. Se o publicador cair antes de marcar o envio, o evento volta com o mesmo `evento_id`. O [ensaio integrado](evidencia.md) mostra duas publicações, uma nota e um aviso.

## Estrutura

```text
2-fechamento-de-pedido/
├── fechamento/
│   ├── saga.py                orquestrador, passos e compensações
│   ├── resiliencia.py         prazo, nova tentativa com recuo exponencial, disjuntor
│   ├── servicos_simulados.py  estoque e provedor de pagamento com modos de falha
│   ├── banco.py               pedidos, histórico da SAGA e outbox na mesma transação
│   ├── mensageria.py          tópico SNS, filas SQS com DLQ e relay do outbox
│   ├── consumidores.py        consumidores idempotentes (inbox) de nota fiscal e notificação
│   └── montagem.py            monta o sistema para a demonstração e os testes
├── tests/test_fechamento.py   testes de concorrência, recuperação e contrato
├── demo.py                    6 cenários principais e a variação 5.1
└── evidencia.md               saída das execuções
```

## Como executar

Use Python 3.13, versão usada na validação. Execute nesta pasta. No PowerShell, use os comandos abaixo. No Linux ou macOS, troque a linha de ativação por `source .venv/bin/activate`.

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python -m pytest -v --no-header
python demo.py
```

## Decisões da POC

- **Orquestração.** O fechamento tem passos com compensação e um estado que o atendimento precisa consultar (incidente I6). Um orquestrador deixa o histórico de cada pedido em um só lugar (`saga_passos`).
- **Chave de idempotência no provedor.** O `pedido_id` vai como chave de idempotência para o provedor de pagamento. Assim, uma nova tentativa depois de um prazo esgotado não gera uma segunda autorização (incidente I2).
- **Outbox.** O evento é gravado na mesma transação da mudança de situação do pedido. O relay publica depois e pode publicar mais de uma vez, por isso os consumidores são idempotentes.
- **Inbox.** Cada consumidor grava o `evento_id` e o efeito de negócio na mesma transação. O mesmo identificador é ignorado na reentrega. Se a confirmação chegar com outro identificador, as chaves de negócio limitam o resultado a uma nota por pedido e um aviso de confirmação por pedido e canal.
- **Mensagem inválida não é apagada.** O SQS a entrega de novo e, após três recebimentos sem sucesso, a move para a DLQ, onde fica para análise sem bloquear a fila.
- **`requer_intervencao`.** Uma reserva ou autorização sem resposta e uma falha na compensação exigem conferência pelo atendimento. O histórico registra a etapa e o motivo.

## Falhas que exigem conferência

Se o prazo expira, o provedor ainda pode concluir a autorização. Uma recusa na tentativa seguinte não resolve a dúvida sobre a primeira chamada. O simulador mantém a reserva em `requer_intervencao` até a conferência. Se o pagamento foi autorizado e a transação de confirmação falha, a SAGA tenta estornar antes de liberar o estoque. O teste força uma falha no INSERT do outbox e verifica os dois resultados possíveis do estorno.

No teste de estoque, 16 trabalhadores processam 1.000 tentativas contra uma unidade em memória. A trava cobre a verificação e a reserva. O teste de inbox simula uma falha antes da emissão e verifica se a mensagem pode ser processada outra vez. O identificador da nota é fictício.

## Como conferir a recuperação

O cenário 3 mostra a recuperação do provedor com um pagamento aprovado. O teste `test_recusa_na_recuperacao_fecha_disjuntor_sem_aprovar_pagamento` verifica o que acontece se o cartão for recusado na primeira resposta após a queda. O disjuntor fecha e zera as falhas consecutivas porque o provedor respondeu. A SAGA cancela o pedido e libera o estoque nesse caso. Se uma tentativa anterior do mesmo pedido ficou sem resposta, a reserva continua pendente de conciliação.

O cenário 5 do `demo.py` repete o mesmo evento. O cenário 5.1 muda apenas o `evento_id`. Nos dois casos, o pedido termina com uma nota e um aviso. O cenário 6 envia uma mensagem inválida e mostra a DLQ fiscal.

Para repetir o teste de falha isolada, execute `python -m pytest -v -k falha_fiscal_isolada` na pasta desta POC. O teste simula três falhas do Fiscal e verifica se Notificações continua funcionando. Depois, reenvia o evento original apenas à fila fiscal e confere a nota, a *inbox* e a quantidade de chamadas ao pagamento. O aviso é um registro local em SQLite.

## Simplificações

- Estoque e pagamento rodam no mesmo processo, como objetos. Em produção são o serviço de Estoque e o adaptador do provedor de pagamento, chamados por HTTP.
- O `VisibilityTimeout` das filas é 0 para a demonstração reprocessar na hora. Em produção é de 30 segundos.
- SQLite em memória substitui o PostgreSQL de cada serviço.
- Os valores de resiliência foram reduzidos para a demonstração rodar em segundos: prazo de 0,5 s para o pagamento (3 s na Parte 4), disjuntor abrindo com 3 falhas e ficando aberto por 1 s (5 falhas e 30 s na Parte 3).
- O tópico e as filas são do tipo padrão. A Parte 6 usa FIFO com `MessageGroupId = pedido_id` nos tópicos de pedidos, para garantir a ordem por pedido. A POC tem um só tipo de evento, então a ordem não muda o resultado.

## Origem do código

O código foi escrito para a Loja Aurora. Os padrões seguem o que as ODAs 05 (falha parcial e disjuntor), 06 (SAGA) e 09 (consumidor idempotente) e a ODA 11 (SNS e SQS com Moto) demonstram (Marco Mendes, [odas-arquitetura-software](https://github.com/aulas-marco/odas-arquitetura-software)). Nenhum arquivo foi copiado das ODAs.
