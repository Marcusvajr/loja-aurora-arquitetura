# POC 2 · Fechamento de pedido

SAGA orquestrada do fechamento de pedido, com estoque e provedor de pagamento simulados, prazo, nova tentativa e disjuntor, padrão *outbox* na publicação de `PedidoConfirmado.v1` e consumidores idempotentes (padrão *inbox*) de nota fiscal e de notificações. O tópico e as filas usam SNS e SQS simulados pelo Moto, a mesma tecnologia escolhida no [ADR-005](../../adr/ADR-005-mensageria.md).

Decisões relacionadas: [Parte 4](../../docs/4-servicos-e-dados.md), [Parte 6](../../docs/6-eventos.md), [ADR-003](../../adr/ADR-003-decomposicao-em-servicos.md), [ADR-005](../../adr/ADR-005-mensageria.md) e o contrato [`pedido-confirmado.yaml`](../../docs/pedido-confirmado.yaml).

## Fluxo

```mermaid
sequenceDiagram
    participant API as API de Pedidos
    participant SAGA as Orquestrador
    participant EST as Estoque
    participant PAG as Provedor de pagamento
    participant DB as Banco de Pedidos (outbox)
    participant REL as Relay do outbox
    participant SNS as Tópico pedido-confirmado.v1
    participant NF as Consumidor fiscal
    API->>SAGA: pedido recebido
    SAGA->>EST: reservar itens
    SAGA->>PAG: autorizar (prazo 0,5 s, 3 tentativas, disjuntor)
    alt autorizado
        SAGA->>DB: situacao=confirmado + evento no outbox (mesma transação)
        REL->>DB: lê pendentes
        REL->>SNS: publica PedidoConfirmado.v1
        SNS-->>NF: fila SQS do fiscal (DLQ após 3 recebimentos)
        NF->>NF: inbox por evento_id + emite NF (mesma transação)
    else recusado ou indisponível
        SAGA->>EST: liberar itens (compensação)
        SAGA->>DB: situacao=cancelado
    end
```

**Texto alternativo:** diagrama de sequência da SAGA. O orquestrador reserva o estoque e pede a autorização do pagamento. Se o pagamento é autorizado, o pedido é confirmado e o evento é gravado no outbox na mesma transação; o relay publica o evento no tópico e o consumidor fiscal emite uma única nota por evento. Se o pagamento é recusado ou está indisponível, o orquestrador libera o estoque e cancela o pedido.

*Figura 1 — Fluxo da POC 2. Fonte: autor.*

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
├── tests/test_fechamento.py   9 testes, um por comportamento exigido
├── demo.py                    6 cenários narrados
└── evidencia.md               saída das execuções
```

## Como executar

Pré-requisito: Python 3.11 ou mais recente. Não precisa de Docker nem de conta na AWS: o Moto simula o SNS e o SQS em memória.

```bash
python -m venv .venv
# Windows (PowerShell): .venv\Scripts\Activate.ps1
# macOS/Linux:          source .venv/bin/activate
pip install -r requirements.txt

python -m pytest -v      # testes
python demo.py           # cenários do evidencia.md
```

## Decisões da POC

- **Orquestração, não coreografia.** O fechamento tem passos com compensação e um estado que o atendimento precisa consultar (incidente I6). Um orquestrador deixa o histórico de cada pedido em um só lugar (`saga_passos`).
- **Chave de idempotência no provedor.** O `pedido_id` vai como chave de idempotência para o provedor de pagamento. Assim, uma nova tentativa depois de um prazo esgotado não gera uma segunda autorização (incidente I2).
- **Outbox.** O evento é gravado na mesma transação da mudança de situação do pedido. O relay publica depois e pode publicar mais de uma vez, por isso os consumidores são idempotentes.
- **Inbox.** Cada consumidor grava o `evento_id` e o efeito de negócio na mesma transação. Um evento repetido viola a chave primária e é ignorado.
- **Mensagem inválida não é apagada.** O SQS a entrega de novo e, no terceiro recebimento, a move para a DLQ, onde fica para análise sem bloquear a fila.
- **`requer_intervencao`.** Quando a compensação também falha, o pedido não é dado como cancelado. Ele fica em um estado próprio, com alerta no log, para o atendimento conferir a reserva.

## Simplificações

- Estoque e pagamento rodam no mesmo processo, como objetos. Em produção são o serviço de Estoque e o adaptador do provedor de pagamento, chamados por HTTP.
- O `VisibilityTimeout` das filas é 0 para a demonstração reprocessar na hora. Em produção é de 30 segundos.
- SQLite em memória substitui o PostgreSQL de cada serviço.
- Os valores de resiliência foram reduzidos para a demonstração rodar em segundos: prazo de 0,5 s para o pagamento (3 s na Parte 4), disjuntor abrindo com 3 falhas e ficando aberto por 1 s (5 falhas e 30 s na Parte 3).
- O tópico e as filas são do tipo padrão. A Parte 6 usa FIFO com `MessageGroupId = pedido_id` nos tópicos de pedidos, para garantir a ordem por pedido. A POC tem um só tipo de evento, então a ordem não muda o resultado.

## Origem do código

O código foi escrito para a Loja Aurora. Os padrões seguem o que as ODAs 05 (falha parcial e disjuntor), 06 (SAGA) e 09 (consumidor idempotente) e a ODA 11 (SNS e SQS com Moto) demonstram (Marco Mendes, [odas-arquitetura-software](https://github.com/aulas-marco/odas-arquitetura-software)). Nenhum arquivo foi copiado das ODAs.
