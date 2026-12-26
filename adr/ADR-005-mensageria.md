# ADR-005 — Amazon SNS + SQS como mensageria, com *outbox* no produtor e *inbox* nos consumidores

**Estado:** aceita

**Data:** 2026-12-14

## Contexto

Depois que o pedido é confirmado, Fiscal, Notificações e Entrega precisam reagir sem que o serviço de Pedidos dependa deles (C6). Uma mensagem não pode gerar dois efeitos (C5), e precisa dar para rastrear o caminho de um pedido entre os serviços (C7). A hipótese inicial é de 8 eventos de pedido por segundo no pico, antes das cópias e dos reenvios. A equipe não tem time de infraestrutura. Este registro decide a topologia, a tecnologia e as garantias de entrega. O conteúdo dos eventos está no contrato `pedido-confirmado.yaml`.

## Forças

- **C6 · Falha externa:** um consumidor fora do ar não pode parar a venda nem atrasar os outros consumidores.
- **C5 · Efeito único:** receber duas cópias do mesmo evento deve produzir uma única nota para o pedido.
- **Ordem por pedido:** se houver confirmação seguida de cancelamento, o consumidor precisa respeitar essa sequência. Uma recusa de pagamento pode gerar cancelamento sem confirmação prévia.
- **Operação:** sem time de infraestrutura, a equipe prioriza um serviço gerenciado que dispense a administração de servidores.
- **Custo:** o volume é pequeno, e pagar por um cluster ligado o tempo todo não se justifica.

## Alternativas

| Alternativa | Independência dos consumidores | Ordem e repetição | Operação | Custo |
| --- | --- | --- | --- | --- |
| Kafka | Cada grupo acompanha sua posição de leitura sem bloquear os demais. | A partição preserva a ordem por chave e permite releitura durante a retenção. | A equipe dimensiona partições e monitora retenção e atraso de leitura. | Na opção provisionada, o cluster é cobrado mesmo com volume baixo. |
| RabbitMQ | Uma fila por assinatura separa o ritmo do Fiscal e das Notificações. | Concorrência e reentregas exigem cuidado para preservar a sequência por pedido. | Mesmo com serviço gerenciado, é preciso dimensionar o broker e acompanhar as filas. | A instância do broker fica ligada o tempo todo. |
| SNS e SQS | Cada assinatura recebe uma cópia em sua fila, com tentativas e DLQ próprias. | Na proposta, FIFO agrupa por pedido. A inbox evita repetir efeitos na reentrega. | A equipe administra permissões, retenção e alarmes, sem manter os servidores do broker. | A cobrança segue o uso e inclui as cópias e as operações nas filas. |
| HTTP direto | O fechamento fica exposto à demora de cada sistema chamado. | A aplicação precisa guardar o que já entregou e controlar a ordem das tentativas. | Dispensa o broker, mas transfere a recuperação das chamadas para Pedidos. | Não há custo de broker. O custo aparece no reenvio que Pedidos passa a manter. |

O Fiscal precisa continuar de onde parou quando o emissor voltar. Uma fila dedicada atende a esse requisito. Se surgir a necessidade de reconstruir meses de histórico, a releitura oferecida por um log ganha peso.

## Decisão

Usar **SNS para distribuir eventos e SQS para manter uma fila por consumidor**. Em produção, os tópicos de pedidos e pós-venda e suas filas serão FIFO. O publicador usa `MessageGroupId = pedido_id` para preservar a sequência no tópico e usa `evento_id` para deduplicação. A ordem entre tópicos é independente.

Pedidos grava a confirmação e a mensagem na mesma transação (*outbox*). Estoque e Pós-venda seguem a mesma regra para os eventos que publicam. O consumidor registra o identificador da mensagem e a alteração local na mesma transação (*inbox*). Após três recebimentos sem sucesso, a mensagem segue para a DLQ da fila.

O **LinkedIn** adotou o Kafka para que novos consumidores pudessem usar os mesmos eventos sem mudar os produtores. A Aurora também precisa desacoplar os consumidores. Por exemplo, se a emissão da nota atrasar, Notificações ainda pode avisar o cliente da confirmação do pedido.

O volume estimado é de 3 mil pedidos por dia × 4 eventos × 30 dias, ou 360 mil eventos de origem por mês, sem contar estoque, cópias ou reenvios. Sem necessidade de reconstruir meses de dados, operar partições e retenção de um log como o do LinkedIn acrescentaria trabalho aos três times.

## Consequências

- **Positivas:** cada consumidor tem fila, ritmo e DLQ próprios. A equipe testa os fluxos locais com Moto e dispensa a administração de servidores de mensageria.
- **Negativas:** dependência de um serviço da AWS (*lock-in*, tratado no ADR-006); sem releitura de histórico; é preciso acompanhar vazão, retenção e atraso por fila.
- **Trabalho adicional:** tabela de outbox e *relay* em Pedidos, Estoque e Pós-venda; tabela de inbox em cada consumidor; alarme de DLQ e de idade da mensagem mais antiga; procedimento de *redrive*.
- **Risco aceito:** atraso de alguns segundos entre a confirmação do pedido e a emissão da nota.

## Evidências

- [Caso LinkedIn no Módulo 5](https://marco-mendes.github.io/arquitetura-software/modulo-5-eventos/casos-reais/) e [aplicação à Loja Aurora](../docs/6-eventos.md).
- A [POC 2](../poc/2-fechamento-de-pedido/evidencia.md) usa um [tópico padrão e duas filas com DLQs](../poc/2-fechamento-de-pedido/fechamento/mensageria.py) no Moto. A republicação gera uma nota e uma notificação. Uma mensagem inválida vai para a DLQ após três recebimentos. Nos [testes de recuperação](../poc/2-fechamento-de-pedido/tests/test_fechamento.py), a falha do Fiscal não impede o aviso ao cliente. O reenvio à fila fiscal preserva o identificador do evento e evita acionar os demais consumidores.
- A POC executa o outbox somente em Pedidos. Ela não mede ordenação FIFO nem executa o módulo de Entrega. Para validar a proposta, inverter a chegada da nota e da confirmação em homologação, repetir uma delas e verificar se há uma única solicitação de coleta. Repetir com cancelamento registrado antes da coleta e verificar se ela fica bloqueada.
- [`pedido-confirmado.yaml`](../docs/pedido-confirmado.yaml): contrato validado pelos consumidores da POC 2.

## Revisão

A equipe deve reavaliar a decisão nestas situações.

- Algum consumidor precisa reler eventos antigos (por exemplo, uma área de dados que quer reconstruir o histórico de pedidos).
- O volume passa de 100 mensagens por segundo de forma sustentada em um tópico FIFO.
- Mais de 10 consumidores assinam o mesmo evento ou surge a necessidade de processar fluxos em tempo real.

Esses números são critérios de revisão propostos. Antes de trocar a tecnologia, medir o atraso por fila e comparar o custo da configuração atual com o de um log distribuído para o mesmo volume.
