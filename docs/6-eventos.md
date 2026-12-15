# Parte 6 · Eventos

Esta parte define os eventos do pedido, o contrato de `PedidoConfirmado.v1`, a topologia de mensageria, a ordem e o paralelismo do consumo, as garantias de entrega com *outbox*, *inbox* e idempotência, o tratamento de mensagens com falha e a tecnologia. Os cenários guias são C5 (efeito único), C6 (falha externa) e C7 (rastreabilidade).

## 6.1 Evento, comando e mensagem

- **Evento:** algo que já aconteceu, no passado, sem saber quem vai reagir. Exemplo: `PedidoConfirmado`.
- **Comando:** um pedido para um destino específico fazer algo, que pode ser recusado. Exemplo: "reservar estoque do pedido X".
- **Mensagem:** o envelope que transporta um evento ou um comando.

No fechamento, os comandos da SAGA (reservar, autorizar, liberar) são chamadas HTTP síncronas do orquestrador (Parte 4). Depois que o pedido é confirmado, o resto do sistema reage a **eventos**, porque o serviço de Pedidos não precisa saber quem emite nota, quem avisa o cliente ou quem chama a transportadora.

## 6.2 Eventos do pedido

| Evento | Produtor | Consumidores | Quando |
| --- | --- | --- | --- |
| `PedidoConfirmado.v1` | Pedidos | Fiscal, Notificações, Entrega | Estoque reservado e pagamento autorizado |
| `PedidoCancelado.v1` | Pedidos | Notificações, Fiscal (cancela NF se já emitida) | Compensação concluída ou cancelamento pelo atendimento |
| `NotaFiscalEmitida.v1` | Pós-venda (Fiscal) | Notificações, Entrega (a NF acompanha o volume) | NF-e autorizada |
| `PedidoDespachado.v1` | Pós-venda (Entrega) | Notificações, Pedidos (atualiza situação) | Coleta feita pela transportadora |
| `PedidoEntregue.v1` | Pós-venda (Entrega) | Notificações, Pedidos | *Webhook* de entrega da transportadora |
| `EstoqueAlterado.v1` | Estoque | Vitrine (CQRS da disponibilidade) | Reserva, liberação, baixa ou entrada de mercadoria |

```mermaid
flowchart LR
    ped["Pedidos"] -->|"PedidoConfirmado.v1<br/>PedidoCancelado.v1"| t1[["tópico pedidos"]]
    t1 --> qf["fila fiscal"] --> fis["Fiscal"]
    t1 --> qn["fila notificações"] --> noti["Notificações"]
    t1 --> qe["fila entrega"] --> ent["Entrega"]
    fis -->|"NotaFiscalEmitida.v1"| t2[["tópico pós-venda"]]
    ent -->|"PedidoDespachado.v1<br/>PedidoEntregue.v1"| t2
    t2 --> qn
    t2 --> qp["fila pedidos"] --> ped
    est["Estoque"] -->|"EstoqueAlterado.v1"| t3[["tópico estoque"]]
    t3 --> qv["fila vitrine"] --> vit["Vitrine"]
```

**Texto alternativo:** Pedidos publica PedidoConfirmado e PedidoCancelado no tópico de pedidos, que tem uma fila para Fiscal, uma para Notificações e uma para Entrega. Fiscal e Entrega publicam no tópico de pós-venda, lido por Notificações e por Pedidos. Estoque publica EstoqueAlterado no tópico de estoque, lido pela Vitrine.

*Figura 1 — Eventos, tópicos e filas. Fonte: autor.*

**Leitura textual da figura:** existem três tópicos. No tópico de pedidos, o serviço de Pedidos publica a confirmação e o cancelamento, e cada consumidor (Fiscal, Notificações e Entrega) tem a própria fila assinando o tópico. No tópico de pós-venda, Fiscal publica a nota emitida e Entrega publica o despacho e a entrega. Notificações lê para avisar o cliente e Pedidos lê para atualizar a situação. No tópico de estoque, o Estoque publica cada mudança de saldo e a Vitrine lê para atualizar a disponibilidade exibida.

## 6.3 Contrato de `PedidoConfirmado.v1`

O contrato está em [`pedido-confirmado.yaml`](pedido-confirmado.yaml), no formato AsyncAPI 3.1 com o esquema em JSON Schema. Os consumidores da [POC 2](../poc/2-fechamento-de-pedido/) validam cada mensagem contra esse esquema.

| Campo | Para que serve |
| --- | --- |
| `evento_id` (UUID) | Chave de idempotência do consumidor |
| `tipo` e `versao` | Identificam o contrato (`PedidoConfirmado`, 1) |
| `ocorrido_em` | Quando o pedido foi confirmado |
| `correlation_id` | Liga o evento à requisição original, para rastrear (C7) |
| `produtor` | Serviço que publicou |
| `dados.pedido_id` | Chave de ordem (seção 6.5) |
| `dados.itens`, `valor_total`, `autorizacao_pagamento`, `endereco_entrega` | O que Fiscal, Entrega e Notificações precisam para agir |

**O que fica fora do evento:** nome, CPF, e-mail e telefone do cliente. Quem precisa desses dados (Fiscal e Notificações) consulta o serviço de Clientes com escopo próprio. Assim, um dado pessoal não fica copiado em todas as filas e DLQs, o que facilita atender um pedido de exclusão pela LGPD. O CEP, a cidade e a UF vão no evento porque a Entrega precisa deles para calcular o frete.

**Evolução:** dentro da versão 1, só campos opcionais novos, e os consumidores ignoram o que não conhecem. Uma mudança incompatível cria `PedidoConfirmado.v2`, publicada em paralelo com a v1 até todos os consumidores migrarem. É a mesma regra da API (Parte 3), aplicada ao evento.

## 6.4 Topologia: *broker*, fila, tópico ou *log*

**Broker ou mediator.** No fechamento, a coordenação é feita por um orquestrador, que cumpre o papel de *mediator* (Parte 4). Depois da confirmação, a topologia é de ***broker***: Pedidos publica e não sabe quem consome. Um consumidor novo, como um futuro serviço de fidelidade, só assina o tópico, sem mudar Pedidos.

| Opção | Como funciona | Serve para a Loja Aurora? |
| --- | --- | --- |
| Fila | Cada mensagem é entregue a um único consumidor | Não sozinha: três serviços precisam do mesmo evento |
| Tópico com uma fila por consumidor | O tópico copia a mensagem para cada fila; cada fila tem seus próprios consumidores, sua DLQ e seu ritmo | **Sim.** Um consumidor lento ou fora do ar não atrasa os outros (C6) |
| *Log* distribuído | As mensagens ficam guardadas por dias e cada consumidor controla de onde lê; dá para reler o histórico | Não é necessário agora: nenhum consumidor precisa reler eventos antigos, e o volume é baixo |

**Escolha:** tópico com uma fila por consumidor (padrão *fan-out*).

## 6.5 Ordem, partição e grupos de consumidores

**Ordem por chave.** Para um mesmo pedido, `PedidoCancelado` não pode ser tratado antes de `PedidoConfirmado`, senão o Fiscal tentaria cancelar uma nota que ainda não existe. A ordem só importa dentro do mesmo pedido, nunca entre pedidos diferentes. Por isso os tópicos de pedidos e de pós-venda são do tipo FIFO, com o `pedido_id` como chave de grupo de mensagens (`MessageGroupId`). Mensagens do mesmo pedido saem em ordem; pedidos diferentes são processados em paralelo.

**Equivalência com partição e grupo de consumidores:**

| Conceito de *log* (Kafka) | Equivalente na solução |
| --- | --- |
| Chave de partição | `MessageGroupId = pedido_id` |
| Grupo de consumidores | Uma fila SQS por serviço consumidor (Fiscal, Notificações, Entrega) |
| Consumidores dentro do grupo | Várias réplicas do Pós-venda lendo a mesma fila; o SQS entrega cada grupo de mensagens a uma réplica por vez |
| Atraso do consumidor (*lag*) | Idade da mensagem mais antiga na fila (`ApproximateAgeOfOldestMessage`), com alarme acima de 5 minutos |

**Capacidade:** no pico, são cerca de 2 pedidos por segundo, o que gera menos de 10 eventos por segundo somando todos os tipos. Uma fila FIFO do SQS aceita 300 operações por segundo sem envio em lote (o limite mais conservador da documentação), uma folga de mais de 30 vezes. O tópico de estoque é padrão (não FIFO), porque o evento leva o saldo absoluto e a Vitrine guarda só o mais recente pelo `ocorrido_em`.

## 6.6 *Outbox*, *inbox* e idempotência

A entrega é **pelo menos uma vez**: uma mensagem pode chegar mais de uma vez, mas não se perde. As três peças abaixo fazem o efeito de negócio acontecer uma vez só.

| Peça | Onde | Problema que resolve | Como |
| --- | --- | --- | --- |
| *Outbox* | Serviço de Pedidos | O pedido é confirmado, mas o evento não é publicado (ou o contrário) | A mudança da situação e o evento são gravados na **mesma transação** no banco de Pedidos. Um *relay* lê o *outbox* e publica. Se o *relay* cair depois de publicar e antes de marcar, publica de novo |
| *Inbox* | Cada consumidor | O mesmo evento chega duas vezes (republicação do *relay* ou reentrega da fila) | O consumidor grava o `evento_id` numa tabela com chave única e o efeito de negócio (a nota, a notificação) na **mesma transação**. Se o `evento_id` já existe, ignora |
| Idempotência nas chamadas externas | Pós-venda | O emissor de NF-e recebe o mesmo pedido de emissão duas vezes | O `pedido_id` vai como identificador da nota no emissor, que recusa a duplicada |

A [POC 2](../poc/2-fechamento-de-pedido/evidencia.md) mostra o *relay* caindo depois de publicar, o evento chegando duas vezes e o consumidor fiscal emitindo uma só nota.

Os tópicos FIFO também descartam duplicadas num intervalo de 5 minutos, mas isso não substitui a *inbox*: uma republicação depois de 5 minutos, ou uma reentrega por prazo de visibilidade esgotado, passaria.

## 6.7 DLQ

Cada fila de consumidor tem uma DLQ (*dead letter queue*). Uma mensagem que falha 3 vezes vai para a DLQ e deixa de bloquear a fila.

| Situação | Vai para a DLQ? | Por quê |
| --- | --- | --- |
| Mensagem fora do contrato (campo obrigatório ausente, tipo errado) | Sim, depois de 3 recebimentos | Não adianta repetir: a mensagem nunca vai ficar válida |
| Emissor de NF-e fora do ar | Não deveria: o consumidor devolve a mensagem com espera crescente e o disjuntor protege o emissor | A falha é temporária |
| Erro de programação no consumidor | Sim, depois de 3 recebimentos | Precisa de correção e reprocessamento |

**Operação da DLQ:** um alarme dispara assim que qualquer DLQ tem uma mensagem. O time dono analisa, corrige a causa e reenvia a mensagem para a fila original com a função de *redrive* do SQS. Como os consumidores são idempotentes, reenviar não duplica efeito. Mensagens na DLQ ficam guardadas por 14 dias. A POC 2 mostra uma mensagem inválida indo para a DLQ do Fiscal depois de 3 recebimentos.

## 6.8 Tecnologia de mensageria

| Critério | Amazon SNS + SQS | RabbitMQ (Amazon MQ) | Kafka (Amazon MSK) |
| --- | --- | --- | --- |
| Operação para equipe sem time de infraestrutura | Nada para operar: serviço gerenciado e sem servidor | Corretor gerenciado, mas com tamanho de instância, versões e manutenção | Cluster gerenciado, mas com partições, retenção e capacidade para planejar |
| *Fan-out* com fila por consumidor e DLQ | Nativo | Nativo (*exchanges* e filas) | Por grupos de consumidores; DLQ é implementada pela aplicação |
| Ordem por chave | FIFO com `MessageGroupId` | Por fila, com um consumidor por vez | Por partição |
| Reler histórico | Não | Não | Sim |
| Custo no volume da loja (menos de 1 milhão de mensagens por mês) | Poucos dólares por mês | Instância ligada o tempo todo | Cluster ligado o tempo todo, o mais caro |
| Teste local | Moto (usado na POC 2) | Contêiner | Contêiner |

**Escolha:** Amazon SNS + SQS. A decisão está no [ADR-005](../adr/ADR-005-mensageria.md).

## Referências

- [`pedido-confirmado.yaml`](pedido-confirmado.yaml) e [POC 2](../poc/2-fechamento-de-pedido/).
- Material da disciplina, Módulo 5: padrões e decisões, caso real LinkedIn.
- HOHPE, Gregor; WOOLF, Bobby. *Enterprise Integration Patterns*. Addison-Wesley, 2003.
- Documentação da AWS sobre filas FIFO do SQS e tópicos FIFO do SNS.
