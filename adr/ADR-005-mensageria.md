# ADR-005 — Amazon SNS + SQS como mensageria, com *outbox* no produtor e *inbox* nos consumidores

**Estado:** aceita

**Data:** 2026-12-14

## Contexto

Depois que o pedido é confirmado, Fiscal, Notificações e Entrega precisam reagir sem que o serviço de Pedidos dependa deles (C6). Uma mensagem não pode gerar dois efeitos (C5), e precisa dar para rastrear o caminho de um pedido entre os serviços (C7). A hipótese inicial é de 8 eventos de pedido por segundo no pico, antes das cópias e dos reenvios. A equipe não tem time de infraestrutura. Este registro decide a topologia, a tecnologia e as garantias de entrega. O conteúdo dos eventos está no contrato `pedido-confirmado.yaml`.

## Forças

- **C6 · Falha externa:** um consumidor fora do ar não pode parar a venda nem atrasar os outros consumidores.
- **C5 · Efeito único:** entrega pelo menos uma vez, com efeito exatamente uma vez.
- **Ordem por pedido:** cancelamento não pode ser tratado antes da confirmação do mesmo pedido.
- **Operação:** sem time de infraestrutura, o ideal é não ter corretor nem cluster para manter.
- **Custo:** o volume é pequeno, e pagar por um cluster ligado o tempo todo não se justifica.

## Alternativas

| Alternativa | Independência dos consumidores | Ordem e repetição | Operação |
| --- | --- | --- | --- |
| Kafka | Cada grupo acompanha sua posição de leitura sem bloquear os demais. | A partição preserva a ordem por chave e permite releitura durante a retenção. | A equipe dimensiona partições e monitora retenção e atraso de leitura. |
| RabbitMQ | Uma fila por assinatura separa o ritmo do Fiscal e das Notificações. | Concorrência e reentregas exigem cuidado para preservar a sequência por pedido. | Mesmo com serviço gerenciado, é preciso dimensionar o broker e acompanhar as filas. |
| SNS e SQS | Cada assinatura recebe uma cópia em sua fila, com tentativas e DLQ próprias. | Na proposta, FIFO agrupa por pedido. A inbox evita repetir efeitos na reentrega. | A equipe administra permissões, retenção e alarmes, sem manter os servidores do broker. |
| HTTP direto | O fechamento fica exposto à demora de cada sistema chamado. | A aplicação precisa guardar o que já entregou e controlar a ordem das tentativas. | Dispensa o broker, mas transfere a recuperação das chamadas para Pedidos. |

O Fiscal precisa continuar de onde parou quando o emissor voltar. Uma fila dedicada atende a esse requisito. Se surgir a necessidade de reconstruir meses de histórico, a releitura oferecida por um log ganha peso.

## Decisão

Adotar **Amazon SNS + SQS**: um tópico por domínio (FIFO para pedidos e pós-venda, com `MessageGroupId = pedido_id`), uma fila por consumidor com DLQ após 3 recebimentos, **outbox** no serviço de Pedidos e **inbox** em cada consumidor.

O caso do **LinkedIn** é usado aqui como argumento a favor e contra. A favor da arquitetura orientada a eventos: quando o LinkedIn saiu do monólito Leo para mais de 150 serviços síncronos, cada nova reação a uma ação do usuário exigia mais uma integração presa à origem. A empresa criou o Kafka em 2011 para que a origem publicasse uma vez e cada sistema interessado lesse no próprio ritmo. A Loja Aurora tem o mesmo formato de problema em escala pequena: a confirmação do pedido precisa de reação de três sistemas, e o incidente I4 mostrou o que acontece quando a origem depende de todos de forma síncrona. Por isso a decisão é publicar eventos, e não chamar cada consumidor.

Contra o Kafka, neste momento: o LinkedIn chegou a trilhões de mensagens por dia e precisou criar ferramentas próprias só para operar os clusters (Cruise Control, Brooklin, Bean Counter). O Kafka resolve volume e releitura de histórico, e a Loja Aurora não tem nenhum dos dois: com 3 mil pedidos por dia e quatro eventos por pedido, a hipótese é de 360 mil eventos de origem em 30 dias, sem incluir cópias, reenvios ou mudanças de estoque. Nenhum consumidor exige releitura de histórico. Adotar o Kafka seria pegar a solução do LinkedIn sem ter o problema do LinkedIn, com um custo de operação que a equipe não tem como pagar. SNS + SQS entrega o desacoplamento que o caso ensina sem esse custo.

## Consequências

- **Positivas:** sem servidores de mensageria para administrar; um consumidor novo só assina o tópico; cada consumidor tem fila, ritmo e DLQ próprios; custo baixo; teste local com Moto.
- **Negativas:** dependência de um serviço da AWS (*lock-in*, tratado no ADR-006); sem releitura de histórico; é preciso acompanhar vazão, retenção e atraso por fila.
- **Trabalho adicional:** tabela de outbox e *relay* no serviço de Pedidos; tabela de inbox em cada consumidor; alarme de DLQ e de idade da mensagem mais antiga; procedimento de *redrive*.
- **Risco aceito:** atraso de alguns segundos entre a confirmação do pedido e a emissão da nota.

## Evidências

- [Caso LinkedIn no Módulo 5](https://marco-mendes.github.io/arquitetura-software/modulo-5-eventos/casos-reais/) e [aplicação à Loja Aurora](../docs/6-eventos.md).
- [POC 2](../poc/2-fechamento-de-pedido/evidencia.md), com SNS e SQS simulados pelo Moto: o mesmo evento publicado duas vezes gera uma só nota fiscal, e uma mensagem fora do contrato vai para a DLQ depois de 3 recebimentos.
- [`pedido-confirmado.yaml`](../docs/pedido-confirmado.yaml): contrato validado pelos consumidores da POC 2.

## Revisão

Reavaliar se:

- algum consumidor precisar reler eventos antigos (por exemplo, uma área de dados que quer reconstruir o histórico de pedidos);
- o volume passar de 100 mensagens por segundo de forma sustentada em um tópico FIFO;
- surgirem mais de 10 consumidores para o mesmo evento, ou a necessidade de processar fluxos em tempo real.

Qualquer um desses gatilhos é sinal a favor de um *log* distribuído (Amazon MSK ou Kinesis).
