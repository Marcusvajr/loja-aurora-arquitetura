# ADR-005 — Amazon SNS + SQS como mensageria, com *outbox* no produtor e *inbox* nos consumidores

**Estado:** aceita

**Data:** 2026-12-15

## Contexto

Depois que o pedido é confirmado, Fiscal, Notificações e Entrega precisam reagir sem que o serviço de Pedidos dependa deles (C6). Uma mensagem não pode gerar dois efeitos (C5), e precisa dar para rastrear o caminho de um pedido entre os serviços (C7). O volume é baixo: menos de 10 eventos por segundo no pico da Black Friday. A equipe não tem time de infraestrutura. Este registro decide a topologia, a tecnologia e as garantias de entrega. O conteúdo dos eventos está no contrato `pedido-confirmado.yaml`.

## Forças

- **C6 · Falha externa:** um consumidor fora do ar não pode parar a venda nem atrasar os outros consumidores.
- **C5 · Efeito único:** entrega pelo menos uma vez, com efeito exatamente uma vez.
- **Ordem por pedido:** cancelamento não pode ser tratado antes da confirmação do mesmo pedido.
- **Operação:** sem time de infraestrutura, o ideal é não ter corretor nem cluster para manter.
- **Custo:** o volume é pequeno, e pagar por um cluster ligado o tempo todo não se justifica.

## Alternativas

1. **Kafka gerenciado (Amazon MSK).** *Log* distribuído, com releitura do histórico e alto volume. Exige planejar partições, retenção e capacidade, e cobra pelo cluster ligado o tempo todo.
2. **RabbitMQ gerenciado (Amazon MQ).** Bom *fan-out* e DLQ nativa. Ainda é uma instância de corretor para dimensionar e atualizar.
3. **Amazon SNS + SQS.** Tópico com uma fila por consumidor, DLQ nativa, FIFO com ordem por chave, sem servidor para operar e cobrança por mensagem.
4. **Chamadas HTTP diretas do serviço de Pedidos para cada consumidor.** Sem infraestrutura nova, mas Pedidos passa a depender da disponibilidade de todos os consumidores, que é o problema do I4.

## Decisão

Adotar **Amazon SNS + SQS**: um tópico por domínio (FIFO para pedidos e pós-venda, com `MessageGroupId = pedido_id`), uma fila por consumidor com DLQ após 3 recebimentos, **outbox** no serviço de Pedidos e **inbox** em cada consumidor.

O caso do **LinkedIn** é usado aqui como argumento a favor e contra. A favor da arquitetura orientada a eventos: quando o LinkedIn saiu do monólito Leo para mais de 150 serviços síncronos, cada nova reação a uma ação do usuário exigia mais uma integração presa à origem. A empresa criou o Kafka em 2011 para que a origem publicasse uma vez e cada sistema interessado lesse no próprio ritmo. A Loja Aurora tem o mesmo formato de problema em escala pequena: a confirmação do pedido precisa de reação de três sistemas, e o incidente I4 mostrou o que acontece quando a origem depende de todos de forma síncrona. Por isso a decisão é publicar eventos, e não chamar cada consumidor.

Contra o Kafka, neste momento: o LinkedIn chegou a trilhões de mensagens por dia e precisou criar ferramentas próprias só para operar os clusters (Cruise Control, Brooklin, Bean Counter). O Kafka resolve volume e releitura de histórico, e a Loja Aurora não tem nenhum dos dois: são menos de 1 milhão de mensagens por mês e nenhum consumidor precisa reler eventos antigos. Adotar o Kafka seria pegar a solução do LinkedIn sem ter o problema do LinkedIn, com um custo de operação que a equipe não tem como pagar. SNS + SQS entrega o desacoplamento que o caso ensina sem esse custo.

## Consequências

- **Positivas:** nada para operar; um consumidor novo só assina o tópico; cada consumidor tem fila, ritmo e DLQ próprios; custo baixo; teste local com Moto.
- **Negativas:** dependência de um serviço da AWS (*lock-in*, tratado no ADR-006); sem releitura de histórico; filas FIFO têm limite de vazão (300 operações por segundo sem envio em lote), suficiente hoje mas a acompanhar.
- **Trabalho adicional:** tabela de outbox e *relay* no serviço de Pedidos; tabela de inbox em cada consumidor; alarme de DLQ e de idade da mensagem mais antiga; procedimento de *redrive*.
- **Risco aceito:** atraso de alguns segundos entre a confirmação do pedido e a emissão da nota.

## Evidências

- [POC 2](../poc/2-fechamento-de-pedido/evidencia.md), com SNS e SQS simulados pelo Moto: o mesmo evento publicado duas vezes gera uma só nota fiscal, e uma mensagem fora do contrato vai para a DLQ depois de 3 recebimentos.
- [`pedido-confirmado.yaml`](../docs/pedido-confirmado.yaml): contrato validado pelos consumidores da POC 2.

## Revisão

Reavaliar se:

- algum consumidor precisar reler eventos antigos (por exemplo, uma área de dados que quer reconstruir o histórico de pedidos);
- o volume passar de 100 mensagens por segundo de forma sustentada em um tópico FIFO;
- surgirem mais de 10 consumidores para o mesmo evento, ou a necessidade de processar fluxos em tempo real.

Qualquer um desses gatilhos é sinal a favor de um *log* distribuído (Amazon MSK ou Kinesis).
