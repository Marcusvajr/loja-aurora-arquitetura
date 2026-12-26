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
| `PedidoCancelado.v1` | Pedidos | Notificações, Fiscal (cancela a nota se emitida) e Entrega (bloqueia a coleta pendente) | Compensação concluída ou cancelamento pelo atendimento |
| `NotaFiscalEmitida.v1` | Pós-venda (Fiscal) | Notificações, Entrega (a NF acompanha o volume) | NF-e autorizada |
| `PedidoDespachado.v1` | Pós-venda (Entrega) | Notificações, Pedidos (atualiza situação) | Coleta feita pela transportadora |
| `PedidoEntregue.v1` | Pós-venda (Entrega) | Notificações, Pedidos | *Webhook* de entrega da transportadora |
| `EstoqueAlterado.v1` | Estoque | Vitrine (CQRS da disponibilidade) | Reserva, liberação, baixa ou entrada de mercadoria |

```mermaid
flowchart TB
    accTitle: Assinaturas dos eventos da Aurora em produção
    accDescr: Os tópicos de pedidos e pós-venda usam FIFO por pedido. Cada consumidor recebe os eventos de interesse na sua fila. A Vitrine aplica a versão mais recente do saldo por SKU.
    ped["Pedidos"] -->|"confirmação e cancelamento"| t1[["SNS · pedidos FIFO"]]
    t1 --> qf["Fila fiscal"] --> fis["Fiscal"]
    t1 --> qe["Fila de entrega"] --> ent["Entrega"]
    t1 --> qn["Fila de notificações"] --> noti["Notificações"]
    fis -->|"nota emitida"| t2[["SNS · pós-venda FIFO"]]
    ent -->|"despacho e entrega"| t2
    t2 -->|"nota emitida"| qe
    t2 -->|"todos"| qn
    t2 -->|"despacho e entrega"| qp["Fila de pedidos"] --> ped
    est["Estoque"] -->|"saldo e versão por SKU"| t3[["SNS · estoque padrão"]]
    t3 --> qv["Fila da vitrine"] --> vit["Vitrine"]
```

*Figura 1 — Eventos, tópicos e filas. Fonte: projeto Loja Aurora.*

**Leitura textual da figura:** Pedidos publica confirmação e cancelamento para Fiscal, Entrega e Notificações. No tópico de pós-venda, Entrega recebe a emissão da nota e Pedidos recebe despacho e entrega. Notificações recebe os três eventos. Cada fila SQS tem uma DLQ própria, omitida para facilitar a leitura. O tópico de estoque alimenta a projeção da Vitrine.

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

Para acompanhar a [proposta de frete da API](3-apis-e-integracoes.md), `dados.valor_total` continua representando os itens. Os campos opcionais `dados.valor_frete` e `dados.valor_a_pagar` levariam os valores confirmados em Pedidos. Fiscal e Notificações precisam entender esses campos antes de ativar a cobrança de frete. Assim, usam o mesmo total autorizado, sem recalcular a tarifa quando a mensagem chegar. O contrato atual e a POC 2 ainda não incluem esses campos.

## 6.4 Topologia: *broker*, fila, tópico ou *log*

**Broker ou mediator.** No fechamento, a coordenação é feita por um orquestrador, que cumpre o papel de *mediator* (Parte 4). Depois da confirmação, a topologia é de ***broker***: Pedidos publica e não sabe quem consome. Um consumidor novo, como um futuro serviço de fidelidade, só assina o tópico, sem mudar Pedidos.

| Opção | Como funciona | Serve para a Loja Aurora? |
| --- | --- | --- |
| Fila | Cada mensagem é entregue a um único consumidor | Não sozinha: três módulos do Pós-venda precisam do mesmo evento |
| Tópico com uma fila por consumidor | O tópico copia a mensagem para cada fila; cada fila tem seus próprios consumidores, sua DLQ e seu ritmo | **Sim.** Um consumidor lento ou fora do ar não atrasa os outros (C6) |
| *Log* distribuído | As mensagens ficam guardadas por dias e cada consumidor controla de onde lê; dá para reler o histórico | Não é necessário agora: nenhum consumidor precisa reler eventos antigos, e o volume é baixo |

**Escolha:** tópico com uma fila por consumidor (padrão *fan-out*).

## 6.5 Ordem, partição e grupos de consumidores

**Ordem por chave.** Uma recusa pode gerar cancelamento sem confirmação. Se um pedido já confirmado for cancelado, o Fiscal precisa receber as mudanças na sequência em que ocorreram. A ordem só importa dentro do mesmo pedido, nunca entre pedidos diferentes. Por isso os tópicos de pedidos e de pós-venda são do tipo FIFO, com o `pedido_id` como chave de grupo de mensagens (`MessageGroupId`). Mensagens do mesmo pedido saem em ordem; pedidos diferentes são processados em paralelo.

Na produção, o tópico e as filas de cada fluxo ordenado serão FIFO. O publicador preserva a sequência do outbox por pedido, com `evento_id` como chave de deduplicação. A ordem não se estende a tópicos diferentes. O módulo de Entrega mantém por pedido o registro de confirmação, emissão fiscal e cancelamento. Se a nota chegar primeiro, Entrega aguarda a confirmação. Um cancelamento já registrado bloqueia a coleta, mesmo se a nota chegar depois. Se a coleta já tiver sido solicitada, a operação precisa conciliar o estado com a transportadora.

A POC 2 usa um tópico padrão e duas filas para Fiscal e Notificações. Ela demonstra reentrega e deduplicação. A ordenação FIFO e o bloqueio de coleta são requisitos da proposta de produção.

**Equivalência com partição e grupo de consumidores:**

| Conceito de *log* (Kafka) | Equivalente na solução |
| --- | --- |
| Chave de partição | `MessageGroupId = pedido_id` |
| Grupo de consumidores | Uma fila SQS por consumidor lógico. Fiscal, Notificações e Entrega pertencem ao Pós-venda, mas consomem em ritmos diferentes |
| Consumidores dentro do grupo | Várias réplicas do Pós-venda lendo a mesma fila; o SQS entrega cada grupo de mensagens a uma réplica por vez |
| Atraso do consumidor (*lag*) | Idade da mensagem mais antiga na fila (`ApproximateAgeOfOldestMessage`), com alarme acima de 5 minutos |

**Capacidade.** Com 2 pedidos por segundo e a hipótese de 4 eventos por pedido, a estimativa inicial é de 8 eventos por segundo, antes de multiplicar pelas assinaturas. Estoque, reenvios e retornos externos precisam de medição separada. Para o saldo, um tópico padrão basta se cada alteração levar o valor absoluto e uma versão crescente por SKU. A Vitrine só aplica versões mais recentes. Isso evita que uma mensagem atrasada volte a oferecer um item esgotado.

## 6.6 *Outbox*, *inbox* e idempotência

A estratégia de entrega é **pelo menos uma vez**. A mesma mensagem pode reaparecer. A recuperação depende do publicador, da retenção da fila e da operação da DLQ. A proposta combina três controles para evitar efeitos duplicados.

| Peça | Onde | Problema que resolve | Como |
| --- | --- | --- | --- |
| *Outbox* | Todo serviço que publica: Pedidos, Estoque e Pós-venda | O dado muda, mas o evento não é publicado (ou o contrário) | A mudança e o evento são gravados na **mesma transação** no banco do serviço. Um *relay* lê o *outbox* e publica. Se o *relay* cair depois de publicar e antes de marcar, publica de novo |
| *Inbox* | Cada consumidor | O mesmo evento chega duas vezes (republicação do *relay* ou reentrega da fila) | O consumidor grava o `evento_id` com chave única e a alteração local na mesma transação. Ignora uma cópia já processada |
| Idempotência nas chamadas externas | Pós-venda | O emissor de NF-e recebe o mesmo pedido de emissão duas vezes | A proposta exige uma referência por operação e pedido. Se a resposta se perder, consultar o resultado no emissor antes de reenviar |

Em Estoque, a reserva e o `EstoqueAlterado` com a nova versão do saldo entram na mesma transação. Sem isso, uma queda entre a reserva e a publicação deixaria a Vitrine com saldo antigo até a próxima alteração do SKU. No Pós-venda, Fiscal e Entrega gravam a nota ou o despacho com o evento correspondente. A POC 2 executa o *outbox* somente em Pedidos.

A transação da *inbox* cobre o banco local. Uma API externa exige suporte a idempotência ou conciliação. A [POC 2](../poc/2-fechamento-de-pedido/evidencia.md) mostra o *relay* caindo depois de publicar, o evento chegando duas vezes e o consumidor fiscal emitindo uma só nota.

Na POC 2, a *inbox* impede que o mesmo `evento_id` gere outro efeito, inclusive se o consumidor cair depois de gravar e antes de excluir a mensagem da fila. Se o produtor gerar outro identificador para a mesma confirmação, a *inbox* aceita o novo evento. Nesse caso, o Fiscal limita a emissão a uma nota por `pedido_id` e Notificações registra uma confirmação por pedido e canal.

Essa chave de Notificações funciona porque a demonstração só consome `PedidoConfirmado.v1`. Em produção, o identificador da operação também deve distinguir o tipo de aviso. Assim, a confirmação da compra não bloqueia o aviso de despacho do mesmo pedido.

Os tópicos FIFO também descartam duplicadas num intervalo de 5 minutos, mas isso não substitui a *inbox*: uma republicação depois de 5 minutos, ou uma reentrega por prazo de visibilidade esgotado, passaria.

## 6.7 DLQ

Cada fila de consumidor tem uma DLQ (*dead letter queue*). Uma mensagem que falha 3 vezes vai para a DLQ e deixa de bloquear a fila.

| Situação | Vai para a DLQ? | Por quê |
| --- | --- | --- |
| Mensagem fora do contrato (campo obrigatório ausente, tipo errado) | Sim, depois de 3 recebimentos | Não adianta repetir: a mensagem nunca vai ficar válida |
| Emissor de NF-e fora do ar | Sim, se a indisponibilidade persistir após três recebimentos | Aguardar recuperação e reprocessar sem duplicar a emissão |
| Erro de programação no consumidor | Sim, depois de 3 recebimentos | Precisa de correção e reprocessamento |

**Recuperação da fila.** A proposta prevê alarme na primeira mensagem da DLQ e retenção de 14 dias. O time responsável identifica a causa e confere o histórico do pedido. Se houver um cancelamento posterior, o Fiscal precisa conciliá-lo antes de emitir uma nota atrasada. Uma mensagem fora do contrato exige corrigir os dados na origem antes do reenvio.

Quando a falha for temporária e o evento continuar válido, o time reenvia a mensagem apenas à fila afetada, preservando o `evento_id`. Republicar no tópico entregaria outra cópia aos consumidores que já concluíram o trabalho. O atendimento confere a situação do pedido, o registro na *inbox* e o efeito esperado.

No [teste de recuperação da POC 2](../poc/2-fechamento-de-pedido/tests/test_fechamento.py), o Fiscal falha três vezes. O pedido permanece confirmado e Notificações registra um aviso. Após a recuperação, o teste copia a mensagem da DLQ para a fila fiscal no Moto e só então remove a cópia da DLQ. O resultado é uma nota, sem nova autorização de pagamento. O teste simula o reenvio manual. O *redrive* gerenciado do SQS e a ordem FIFO ainda precisam de validação em homologação.

## 6.8 Tecnologia de mensageria

| Critério | Amazon SNS + SQS | RabbitMQ (Amazon MQ) | Kafka (Amazon MSK) |
| --- | --- | --- | --- |
| Operação para equipe sem time de infraestrutura | Gerenciado, com políticas, filas e alarmes sob responsabilidade dos times | Corretor gerenciado, mas com tamanho de instância, versões e manutenção | Cluster gerenciado, mas com partições, retenção e capacidade para planejar |
| *Fan-out* com fila por consumidor e DLQ | Nativo | Nativo (*exchanges* e filas) | Por grupos de consumidores; DLQ é implementada pela aplicação |
| Ordem por chave | FIFO com `MessageGroupId` | Por fila, com um consumidor por vez | Por partição |
| Reler histórico | Não previsto nesta configuração | Não previsto com filas clássicas | Sim |
| Modelo de custo | Por uso, incluindo cópias e operações nas filas | Instância ligada o tempo todo | Na opção com capacidade provisionada, o custo inclui o cluster e a retenção |
| Teste local | Moto (usado na POC 2) | Contêiner | Contêiner |

**Escolha:** Amazon SNS + SQS. A decisão está no [ADR-005](../adr/ADR-005-mensageria.md).

## Referências

- [`pedido-confirmado.yaml`](pedido-confirmado.yaml) e [POC 2](../poc/2-fechamento-de-pedido/).
- Material da disciplina, Módulo 5: padrões e decisões, caso real LinkedIn.
- HOHPE, Gregor; WOOLF, Bobby. *Enterprise Integration Patterns*. Addison-Wesley, 2003.
- Documentação da AWS sobre filas FIFO do SQS e tópicos FIFO do SNS.

## Decisão registrada

[ADR-005 — Mensageria](../adr/ADR-005-mensageria.md) · [Caso LinkedIn no material da disciplina](https://marco-mendes.github.io/arquitetura-software/modulo-5-eventos/casos-reais/)
