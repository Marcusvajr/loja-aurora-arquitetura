# ADR-006 — ECS com Fargate para serviços contínuos e Lambda para tarefas por evento

**Estado:** aceita

**Data:** 2026-12-14

## Contexto

O ADR-003 definiu cinco serviços, mais o gateway e dois BFFs. Cada componente contínuo precisa rodar com pelo menos duas réplicas, escalar no pico de 120 pedidos por minuto (com o catálogo estimado em cerca de 1.000 visualizações por segundo) e ser implantado pela esteira (ADR-004). A equipe tem 15 pessoas e nenhum time de infraestrutura. Este registro decide o modelo de execução, o provedor, a região e a estratégia de zonas. O dimensionamento se aplica à arquitetura de destino. A [Parte 7](../docs/7-nuvem-e-implantacao.md) detalha a esteira e a reversão por modelo de execução.

## Forças

- **C1 · Pico:** escalar em minutos, por serviço, e voltar a encolher depois.
- **C4 · Implantação independente:** cada time implanta seu serviço sem coordenar com os outros.
- **Operação:** ninguém na equipe é dedicado a manter servidores, *cluster* ou atualizações de sistema operacional.
- **Custo:** a carga tem picos fortes (Black Friday e datas comerciais) e vales longos.
- **Disponibilidade:** se uma zona cair, as demais devem manter a loja acessível. A criação de pedidos pode sofrer uma pausa curta durante a troca de primário do Redis e a verificação do contador de requisições, do carrinho e da cotação de frete.

## Alternativas

| Alternativa | Picos e disponibilidade | Custo no período ocioso | Trabalho da equipe | Implantação independente |
| --- | --- | --- | --- | --- |
| EC2 | Grupos por zona ampliam a capacidade conforme novas máquinas ficam prontas. | As instâncias mínimas continuam ligadas fora do pico. | A equipe atualiza o sistema operacional e as imagens das máquinas. | Cada serviço pode ter seu grupo de máquinas, com uma imagem de máquina por serviço. |
| EKS | Pods podem aumentar rapidamente se os nós tiverem capacidade livre. | A capacidade mínima e o plano de controle geram custo mesmo com pouco tráfego. | A equipe gerencia versões do cluster, rede e complementos. | Cada serviço tem seu `Deployment`. Os times compartilham a versão do cluster. |
| ECS e Lambda | Tarefas em zonas distintas atendem pedidos. A fila absorve as fotos até que a função consiga processá-las. | As réplicas mínimas têm custo contínuo. A geração de miniaturas varia com o uso. | A equipe mantém imagens, permissões e alarmes. O provedor administra os servidores. | Cada serviço ou função é publicado pela própria esteira. |
| Tudo em Lambda | A concorrência cresce com as chamadas, mas a partida a frio pode afetar o p95. | Sem capacidade provisionada, o custo de execução cai nos períodos sem chamadas. | A equipe controla concorrência e conexões ao banco para evitar sobrecarga no pico. | Cada função é publicada sozinha, mas um serviço se divide em várias funções para coordenar. |

Manter as APIs prontas reduz o risco de atraso no checkout, ao custo de réplicas ativas fora do pico. Para as miniaturas, o intervalo entre lotes favorece pagar por execução.

## Decisão

Adotar ECS com Fargate para as APIs e consumidores e Lambda para tarefas por evento, na região `sa-east-1` com três zonas de disponibilidade, banco RDS Multi-AZ e *backups* em uma segunda região. O Pós-venda mantém a cotação e o consumo regular em tarefas sob demanda. Apenas a expansão dos consumidores pode usar Fargate Spot. A Lambda processa fotos em lotes de até 10 mensagens. O limite proposto de 20 execuções simultâneas protege a capacidade das outras funções, mas pode aumentar o tempo de espera na fila.

O **iFood** precisou atender aos picos do almoço e do jantar sem manter toda a capacidade no período de menor movimento. A Aurora tem picos em datas comerciais. O princípio aproveitável é separar a carga regular da capacidade temporária. A equipe pode avaliar desconto para a base depois de medir o uso. Para o fechamento, a expansão usa capacidade sob demanda. Somente consumidores que toleram reentrega usam Spot na expansão.

O iFood passou a operar Kubernetes em outra escala. Com cinco serviços e sem equipe dedicada à plataforma, a Aurora assume o custo das tarefas mínimas no Fargate para reduzir o trabalho com servidores. Para miniaturas, a função só executa quando há fotos na fila.

## Consequências

- **Positivas:** sem gerenciar os nós do cluster; escala por serviço; réplicas em zonas diferentes; custo proporcional ao uso nas partes por evento.
- **Negativas:** dependência de serviços específicos da AWS (definição de tarefa do ECS, SNS, SQS, Cognito); menos controle fino que Kubernetes; o custo por unidade de processamento precisa ser comparado com EC2 para a carga real.
- **Trabalho adicional:** Terraform para a infraestrutura; SAM para as funções; regras de escala e escala programada antes das datas de pico; alarmes de custo.
- **Risco aceito:** a queda da região pode interromper a venda. O objetivo de quatro horas ainda depende de um teste de restauração.

## Evidências

- [Caso iFood no Módulo 6](https://marco-mendes.github.io/arquitetura-software/modulo-6-nuvem/casos-reais/) e [aplicação à Loja Aurora](../docs/7-nuvem-e-implantacao.md).
- [POC 3](../poc/3-implantacao/evidencia.md): função acionada por evento gerando miniatura e mandando a mensagem inválida para a DLQ, com a infraestrutura descrita como código em [`template.yaml`](../poc/3-implantacao/infra/template.yaml).
- Os [testes no Moto](../poc/3-implantacao/tests/test_funcao.py) cobrem lote misto, reentrega e fotos de mesmo nome com extensões distintas. O [teste do SAM](../poc/3-implantacao/tests/test_infra.py) confere a ligação entre os recursos. Não houve implantação na AWS.
- Na [estimativa de capacidade](../docs/7-nuvem-e-implantacao.md), uma tarefa atende, por hipótese, 100 requisições por segundo. Incluindo o frete, a Vitrine precisaria de 5 tarefas para 408 requisições por segundo ou 14 para 1.308. Para o segundo cenário, a estimativa é de 21 tarefas na Vitrine, 21 no gateway, 12 no BFF Web e 9 no BFF Móvel. Com a hipótese de 60% das chamadas nos canais web e 40% no aplicativo, restariam respectivamente 14, 14, 8 e 6 tarefas após perder uma zona. Se os dois caches estiverem frios, o teto inicial de 24 não cobre ao mesmo tempo o pico e essa falha.

## Revisão

A equipe deve reavaliar a decisão nestas situações.

- Se o ensaio de perda de zona ultrapassar 300 ms no p95 da página de produto ou 800 ms no registro do pedido, rever primeiro a distribuição das tarefas, os caches e os limites de escala.
- No ensaio da [Parte 7](../docs/7-nuvem-e-implantacao.md), medir a pausa desde o bloqueio do primeiro pedido até a primeira compra confirmada por SKU, com a busca ainda fora do ar. Se o fechamento continuar bloqueado depois da recuperação do Redis e das conferências, rever a dependência do carrinho e da cotação em relação ao cache.
- A operação ultrapassa 15 serviços ou ganha uma equipe dedicada à plataforma. Comparar o custo de operar EKS com o de manter o ECS.
- O custo por pedido sobe por dois trimestres seguidos sem aumento no volume. Separar o gasto fixo com as tarefas do gasto variável com as funções.
- O teste de recuperação não atinge o RTO de quatro horas ou o RPO de quinze minutos, ou a operação exige continuidade durante a perda da região. Rever a estratégia de recuperação antes de contratar uma segunda região ativa.
