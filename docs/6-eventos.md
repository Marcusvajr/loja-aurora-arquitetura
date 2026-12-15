# Parte 6 · Eventos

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
flowchart TB
    accTitle: Tópicos e filas de eventos
    accDescr: Pedidos, Pós-venda e Estoque publicam em tópicos próprios. Cada consumidor recebe eventos pela sua fila.
    ped["Pedidos"] -->|"PedidoConfirmado.v1 · PedidoCancelado.v1"| t1[["tópico pedidos"]]
    t1 --> qf["fila fiscal"] --> fis["Fiscal"]
    t1 --> qn["fila notificações"] --> noti["Notificações"]
    t1 --> qe["fila entrega"] --> ent["Entrega"]
    fis -->|"NotaFiscalEmitida.v1"| t2[["tópico pós-venda"]]
    ent -->|"PedidoDespachado.v1 · PedidoEntregue.v1"| t2
    t2 -->|"NotaFiscalEmitida.v1"| qe
    t2 --> qn
    t2 --> qp["fila pedidos"] --> ped
    est["Estoque"] -->|"EstoqueAlterado.v1"| t3[["tópico estoque"]]
    t3 --> qv["fila vitrine"] --> vit["Vitrine"]
```

*Figura 1 — Eventos, tópicos e filas. Fonte: projeto Loja Aurora.*

**Leitura textual da figura:** existem três tópicos. No tópico de pedidos, o serviço de Pedidos publica a confirmação e o cancelamento, e cada consumidor (Fiscal, Notificações e Entrega) tem a própria fila assinando o tópico. No tópico de pós-venda, Fiscal publica a nota emitida e Entrega publica o despacho e a entrega. Notificações lê para avisar o cliente, Entrega recebe a nota emitida e Pedidos atualiza a situação. No tópico de estoque, o Estoque publica cada mudança de saldo e a Vitrine lê para atualizar a disponibilidade exibida.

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

**O que fica fora do evento:** nome, CPF, e-mail e telefone do cliente. Quem precisa desses dados (Fiscal e Notificações) consulta a API do módulo de Clientes com escopo próprio. Assim, um dado pessoal não fica copiado em todas as filas e DLQs, o que facilita atender um pedido de exclusão pela LGPD. CEP, cidade, UF e identificadores continuam sujeitos a controle de acesso por permitirem associação ao cliente. A entrega completa depende da consulta autorizada ao cadastro.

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

**Ordem por chave.** Uma recusa pode gerar cancelamento sem confirmação. Se um pedido já confirmado for cancelado, o Fiscal precisa receber as mudanças na sequência em que ocorreram. A ordem só importa dentro do mesmo pedido, nunca entre pedidos diferentes. Por isso os tópicos de pedidos e de pós-venda são do tipo FIFO, com o `pedido_id` como chave de grupo de mensagens (`MessageGroupId`). Mensagens do mesmo pedido saem em ordem; pedidos diferentes são processados em paralelo.

Na produção, o tópico e as filas de cada fluxo ordenado serão FIFO. O publicador preserva a sequência do outbox por pedido, com `evento_id` como chave de deduplicação. A ordem não se estende a tópicos diferentes. O módulo de Entrega registra a confirmação e a emissão fiscal e só solicita coleta após receber ambas, desde que não haja cancelamento. A POC usa um tópico padrão com um só tipo de evento e duas filas. Ela demonstra repetição, sem testar a ordem FIFO.

**Equivalência com partição e grupo de consumidores:**

| Conceito de *log* (Kafka) | Equivalente na solução |
| --- | --- |
| Chave de partição | `MessageGroupId = pedido_id` |
| Grupo de consumidores | Uma fila SQS por serviço consumidor (Fiscal, Notificações, Entrega) |
| Consumidores dentro do grupo | Várias réplicas do Pós-venda lendo a mesma fila; o SQS entrega cada grupo de mensagens a uma réplica por vez |
| Atraso do consumidor (*lag*) | Idade da mensagem mais antiga na fila (`ApproximateAgeOfOldestMessage`), com alarme acima de 5 minutos |

**Capacidade.** Com 2 pedidos por segundo e a hipótese de 4 eventos por pedido, a estimativa inicial é de 8 eventos por segundo, antes de multiplicar pelas assinaturas. Estoque, reenvios e retornos externos precisam de medição separada. Para o saldo, um tópico padrão basta se cada alteração levar o valor absoluto e uma versão crescente por SKU. A Vitrine só aplica versões mais recentes. Isso evita que uma mensagem atrasada volte a oferecer um item esgotado.

## 6.6 *Outbox*, *inbox* e idempotência

A estratégia de entrega é **pelo menos uma vez**. A mesma mensagem pode reaparecer. A recuperação depende do publicador, da retenção da fila e da operação da DLQ. As três peças abaixo fazem o efeito de negócio acontecer uma vez só.

| Peça | Onde | Problema que resolve | Como |
| --- | --- | --- | --- |
| *Outbox* | Serviço de Pedidos | O pedido é confirmado, mas o evento não é publicado (ou o contrário) | A mudança da situação e o evento são gravados na **mesma transação** no banco de Pedidos. Um *relay* lê o *outbox* e publica. Se o *relay* cair depois de publicar e antes de marcar, publica de novo |
| *Inbox* | Cada consumidor | O mesmo evento chega duas vezes (republicação do *relay* ou reentrega da fila) | O consumidor grava o `evento_id` numa tabela com chave única e o efeito de negócio (a nota, a notificação) na **mesma transação**. Se o `evento_id` já existe, ignora |
| Idempotência nas chamadas externas | Pós-venda | O emissor de NF-e recebe o mesmo pedido de emissão duas vezes | O `pedido_id` vai como identificador da nota no emissor, que recusa a duplicada |

A [POC 2](../poc/2-fechamento-de-pedido/evidencia.md) mostra o *relay* caindo depois de publicar, o evento chegando duas vezes e o consumidor fiscal emitindo uma só nota.

Na POC 2, a tabela de notas também exige que o `pedido_id` seja único. A chave da inbox evita processar duas vezes o mesmo `evento_id`. A restrição por pedido evita uma segunda nota se o produtor repetir a confirmação com outro `evento_id`. Essa regra vale para o cenário de uma nota por pedido da demonstração.

Os tópicos FIFO também descartam duplicadas num intervalo de 5 minutos, mas isso não substitui a *inbox*: uma republicação depois de 5 minutos, ou uma reentrega por prazo de visibilidade esgotado, passaria.

## 6.7 DLQ

Cada fila de consumidor tem uma DLQ (*dead letter queue*). Uma mensagem que falha 3 vezes vai para a DLQ e deixa de bloquear a fila.

| Situação | Vai para a DLQ? | Por quê |
| --- | --- | --- |
| Mensagem fora do contrato (campo obrigatório ausente, tipo errado) | Sim, depois de 3 recebimentos | Não adianta repetir: a mensagem nunca vai ficar válida |
| Emissor de NF-e fora do ar | Sim, se a indisponibilidade persistir após três recebimentos | Aguardar recuperação e reprocessar sem duplicar a emissão |
| Erro de programação no consumidor | Sim, depois de 3 recebimentos | Precisa de correção e reprocessamento |

**Operação da DLQ:** um alarme dispara assim que qualquer DLQ tem uma mensagem. O time dono analisa, corrige a causa e reenvia a mensagem para a fila original com a função de *redrive* do SQS. Como os consumidores são idempotentes, reenviar não duplica efeito. Mensagens na DLQ ficam guardadas por 14 dias. A POC 2 mostra uma mensagem inválida indo para a DLQ do Fiscal depois de 3 recebimentos.

## 6.8 Tecnologia de mensageria

| Critério | Amazon SNS + SQS | RabbitMQ (Amazon MQ) | Kafka (Amazon MSK) |
| --- | --- | --- | --- |
| Operação para equipe sem time de infraestrutura | Gerenciado, com políticas, filas e alarmes sob responsabilidade dos times | Corretor gerenciado, mas com tamanho de instância, versões e manutenção | Cluster gerenciado, mas com partições, retenção e capacidade para planejar |
| *Fan-out* com fila por consumidor e DLQ | Nativo | Nativo (*exchanges* e filas) | Por grupos de consumidores; DLQ é implementada pela aplicação |
| Ordem por chave | FIFO com `MessageGroupId` | Por fila, com um consumidor por vez | Por partição |
| Reler histórico | Não previsto nesta configuração | Não previsto com filas clássicas | Sim |
| Modelo de custo | Por uso, incluindo cópias e operações nas filas | Instância ligada o tempo todo | Cluster ligado o tempo todo, o mais caro |
| Teste local | Moto (usado na POC 2) | Contêiner | Contêiner |

**Escolha:** Amazon SNS + SQS. A decisão está no [ADR-005](../adr/ADR-005-mensageria.md).

## Referências

- [`pedido-confirmado.yaml`](pedido-confirmado.yaml) e [POC 2](../poc/2-fechamento-de-pedido/).
- Material da disciplina, Módulo 5: padrões e decisões, caso real LinkedIn.
- HOHPE, Gregor; WOOLF, Bobby. *Enterprise Integration Patterns*. Addison-Wesley, 2003.
- Documentação da AWS sobre filas FIFO do SQS e tópicos FIFO do SNS.

## Decisão registrada

[ADR-005 — Mensageria](../adr/ADR-005-mensageria.md) · [Caso LinkedIn no material da disciplina](https://marco-mendes.github.io/arquitetura-software/modulo-5-eventos/casos-reais/)
