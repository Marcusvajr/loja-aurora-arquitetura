# ADR-006 — ECS com Fargate para os serviços, Lambda para tarefas por evento e serviços gerenciados para dados, numa região com três zonas

**Estado:** aceita

**Data:** 2026-12-15

## Contexto

O ADR-003 definiu cinco serviços, mais o gateway e dois BFFs. Cada um precisa rodar com pelo menos duas réplicas, escalar no pico de 120 pedidos por minuto (com o catálogo em cerca de 1.000 visualizações por segundo) e ser implantado pela esteira (ADR-004). A equipe tem 15 pessoas e nenhum time de infraestrutura. Este registro decide o modelo de execução, o provedor, a região e a estratégia de zonas. A estratégia de *rollout* e os detalhes da esteira estão na Parte 7.

## Forças

- **C1 · Pico:** escalar em minutos, por serviço, e voltar a encolher depois.
- **C4 · Implantação independente:** cada time implanta seu serviço sem coordenar com os outros.
- **Operação:** ninguém na equipe é dedicado a manter servidores, *cluster* ou atualizações de sistema operacional.
- **Custo:** a carga tem picos fortes (Black Friday e datas comerciais) e vales longos.
- **Disponibilidade:** a queda de uma zona não pode parar a venda.

## Alternativas

1. **Máquinas virtuais (EC2) com grupos de escala.** Controle total, mas a equipe passa a cuidar de sistema operacional, *patches* e imagens de máquina.
2. **Kubernetes gerenciado (EKS).** Padrão de mercado e portável, mas o *cluster* ainda exige atualização de versão, complementos, rede e alguém que entenda a plataforma a fundo.
3. **ECS com Fargate para os serviços contínuos, Lambda para tarefas por evento e serviços gerenciados para dados.** Sem servidor nem *cluster* para manter; cada serviço escala sozinho.
4. **Tudo em Lambda.** Nada para manter e paga por uso, mas o fechamento é síncrono e contínuo, com conexões a banco, e o tempo de partida a frio pesaria no p95 de 800 ms.

## Decisão

Adotar a alternativa 3, na região `sa-east-1` com três zonas de disponibilidade, banco RDS Multi-AZ e *backups* em uma segunda região. Os consumidores de filas usam Fargate Spot.

O caso do **iFood** é o argumento. O iFood saiu de uma estrutura própria e foi para a AWS para comprar capacidade de forma elástica, porque o negócio tem dois picos por dia (almoço e jantar) com vales entre eles. Em 2018, no pico, mantinha mais de 500 instâncias, compradas de três formas: cerca de 25% reservadas para a base que nunca desliga, cerca de 60% *spot* para a carga que tolera interrupção e o resto sob demanda para a folga. A Loja Aurora tem o mesmo formato de carga, com picos em datas comerciais. A decisão copia a ideia, não o tamanho: base contratada com desconto (*Savings Plan*) para as réplicas mínimas, sob demanda para o pico e *spot* para os consumidores de fila, que toleram interrupção porque a mensagem volta para a fila.

O caso também explica por que não Kubernetes agora. O iFood adotou Kubernetes depois, quando já tinha escala e equipe para isso, e registrou 40% de redução de custo, chegando a cerca de 2.000 microsserviços. Mais tarde, trocou até o Kafka gerenciado por uma plataforma totalmente gerenciada, porque dimensionar *cluster* e aplicar atualização estava consumindo o tempo dos engenheiros. Se isso aconteceu com uma empresa com times de plataforma, com 15 pessoas e cinco serviços o custo de operar um *cluster* seria maior que o benefício. O conselho que fecha o vídeo do iFood de 2018 também vale aqui: desenhar como o sistema deveria ser na nuvem, e não apenas mover o que existe. Por isso o Rehost foi descartado na Parte 7.

## Consequências

- **Positivas:** sem servidor nem *cluster* para manter; escala por serviço; réplicas em zonas diferentes; custo proporcional ao uso nas partes por evento.
- **Negativas:** dependência de serviços específicos da AWS (definição de tarefa do ECS, SNS, SQS, Cognito); menos controle fino que Kubernetes; Fargate custa mais por vCPU que EC2 equivalente.
- **Trabalho adicional:** Terraform para a infraestrutura; SAM para as funções; regras de escala e escala programada antes das datas de pico; alarmes de custo.
- **Risco aceito:** sem segunda região ativa, a queda da região inteira deixa a loja fora do ar por até 4 horas.

## Evidências

- [POC 3](../poc/3-implantacao/evidencia.md): função acionada por evento gerando miniatura e mandando a mensagem inválida para a DLQ, com a infraestrutura descrita como código em [`template.yaml`](../poc/3-implantacao/infra/template.yaml).
- Tabela de capacidade da Parte 7, a confirmar com teste de carga no perfil do cenário C1 antes da Black Friday.

## Revisão

Reavaliar se:

- o número de serviços passar de 15, ou a equipe ganhar pessoas dedicadas a plataforma (sinal a favor de EKS);
- o custo por pedido subir dois trimestres seguidos sem aumento de pedidos;
- o negócio exigir ficar no ar mesmo com a perda de uma região inteira (sinal a favor de uma segunda região ativa).
