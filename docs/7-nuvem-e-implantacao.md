# Parte 7 · Nuvem e implantação

## 7.1 Modelo de execução por serviço

A AWS foi escolhida como provedor porque oferece os serviços gerenciados usados nas Partes 5 e 6 (Cognito, Secrets Manager, SNS, SQS) e tem região no Brasil.

| Componente | Modelo de execução | Serviço AWS | Por que |
| --- | --- | --- | --- |
| Gateway (Kong), BFFs, Vitrine, Pedidos, Estoque, Pagamentos | Contêiner gerenciado sem servidor para administrar (PaaS de contêiner) | ECS com Fargate | Carga contínua e síncrona; sem máquina virtual para manter |
| Pós-venda (consumidores de fiscal, entrega e notificações, mais a API de cotação) | Base regular com tarefas extras interrompíveis | ECS com Fargate e Fargate Spot | A API de cotação roda na base regular. O restante é carga assíncrona: se a tarefa for interrompida, a mensagem volta para a fila |
| Geração de miniaturas, importação do catálogo | Função acionada por evento (FaaS) | Lambda | Carga rara e em rajadas: paga só quando roda ([POC 3](../poc/3-implantacao/)) |
| Bancos relacionais | Banco gerenciado (PaaS) | RDS PostgreSQL Multi-AZ | *Backup*, *failover* e atualização feitos pelo provedor |
| Busca | Gerenciado | OpenSearch Service | Busca textual do catálogo |
| Carrinho, cache e contador de limite de tráfego | Gerenciado | ElastiCache (Redis) | Dados temporários com acesso rápido |
| Mensageria | Sem servidor | SNS + SQS | ADR-005 |
| Identidade dos clientes | SaaS | Cognito | OAuth 2.0 e OIDC prontos (Parte 5) |
| Páginas e imagens do catálogo | CDN | CloudFront + S3 | Absorve a maior parte das 60 mil visualizações por minuto (C1) |

A decisão de usar ECS com Fargate e Lambda, em vez de Kubernetes ou máquinas virtuais, está no [ADR-006](../adr/ADR-006-modelo-de-execucao.md).

## 7.2 Regiões e zonas

- **Região principal.** São Paulo (`sa-east-1`), partindo da hipótese de que o público se concentra no Brasil. A latência precisa ser medida.
- **Zonas.** A rede prevê três zonas. Em condições normais, cada serviço contínuo usa pelo menos duas tarefas em zonas distintas. A terceira recebe capacidade adicional no pico. RDS Multi-AZ mantém uma instância em espera em outra zona. A equipe deve verificar a troca de instância e o tempo de recuperação em simulações de falha.
- **Recuperação de desastre.** Proponho cópias criptografadas em uma segunda região, sem mantê-la ativa. O objetivo é recuperar a operação em até quatro horas (RTO) e perder no máximo quinze minutos de dados (RPO). Para isso, é necessário monitorar o atraso da replicação e testar restaurações. O uso de `us-east-1` no desenho depende da avaliação prévia da transferência internacional e dos controles de proteção de dados. A região principal no Brasil, sozinha, não resolve essa questão.

```mermaid
flowchart TB
    accTitle: Entrada e distribuição das tarefas em São Paulo
    accDescr: As duas entradas distribuem tráfego a réplicas do gateway. As tarefas usam o banco ativo de cada serviço. O banco em espera recebe a replicação.
    web["Site e aplicativo"] --> cf["CloudFront"]
    suporte["Atendimento interno"] --> alb
    cf --> alb["ALB web"]
    cad["Marketplace e coletores"] --> par["Entrada com mTLS"]
    subgraph regiao["São Paulo · sa-east-1"]
        alb --> gw["Réplicas do gateway em zonas distintas"]
        par --> gw
        gw --> a["Zona A · tarefas regulares"]
        gw --> b["Zona B · tarefas regulares"]
        gw --> c["Zona C · expansão no pico"]
        a --> db[("Zona A · RDS ativo")]
        b --> db
        c --> db
        db -.->|"replicação síncrona"| espera[("Zona B · RDS em espera")]
    end
    db -.->|"backup criptografado proposto"| dr[("us-east-1 · recuperação")]
```

*Figura 1 — Implantação em uma região com três zonas. Fonte: projeto Loja Aurora.*

**Leitura textual da figura:** site e aplicativo passam pela CDN. O atendimento acessa o gateway pelo balanceador web com autenticação corporativa. Parceiros e coletores usam a entrada com certificado. O gateway encaminha as chamadas para tarefas saudáveis. As zonas A e B atendem a carga regular, e a zona C permite expansão. O par RDS representa o banco de um serviço. Em caso de falha, a instância em espera assume após a troca. A cópia para outra região depende de avaliação prévia e teste de restauração.

**Escopo do desenho.** O gateway também roda no Fargate. Cada serviço acessa apenas a própria base. A figura mostra um par de instâncias como exemplo e omite as filas, as funções e os caches. A redundância de Redis e OpenSearch depende da configuração escolhida.

## 7.3 Doze fatores

| Fator | Como os serviços atendem |
| --- | --- |
| I. Base de código | Um repositório por serviço, com uma esteira cada |
| II. Dependências | Declaradas e com versão fixa (`requirements.txt` nas POCs) |
| III. Configuração | Por variável de ambiente; segredos vêm do Secrets Manager (POC 1 e POC 3) |
| IV. Serviços de apoio | Banco, Redis e filas acessados por endereço configurável; trocar o banco de homologação pelo de produção é só configuração |
| V. *Build*, *release*, execução | A esteira gera uma imagem imutável por *commit*; a *release* é imagem + configuração do ambiente |
| VI. Processos | Serviços sem estado na memória: carrinho no Redis, pedidos no PostgreSQL; qualquer réplica atende qualquer requisição |
| VII. Vínculo de porta | Cada serviço expõe HTTP na própria porta (8000 e 8001 na POC 1) |
| VIII. Concorrência | Escala adicionando réplicas, não aumentando a máquina |
| IX. Descartabilidade | Sobe em segundos e trata o sinal de parada terminando as requisições em andamento; o consumidor não apaga a mensagem antes de terminar |
| X. Paridade entre ambientes | Homologação usa a mesma imagem e a mesma infraestrutura como código de produção, em tamanho menor |
| XI. *Logs* | Saída padrão em JSON, coletada pela plataforma (CloudWatch) |
| XII. Processos administrativos | Migrações de banco rodam como tarefa única na esteira, com a mesma imagem |

## 7.4 Capacidade para 120 pedidos por minuto

Os números abaixo partem do enunciado e de suposições marcadas. Antes da Black Friday, eles precisam ser confirmados com teste de carga no perfil do cenário C1.

| Fluxo | Cálculo | Requisições por segundo no pico |
| --- | --- | --- |
| Criação de pedidos | 120 por minuto | 2 |
| Consultas de pedido (acompanhamento) | Suposição: 5 consultas por pedido | 10 |
| Chamadas internas do fechamento | 3 chamadas no sucesso (conferir preço, reservar e autorizar) | 6, sem compensações nem repetições |
| Cotações de frete | Suposição: 3 cotações por pedido, da Vitrine ao Pós-venda | 6 |
| Visualizações de produto | 60 mil por minuto (C1) | 1.000 na CDN |
| Visualizações que chegam à Vitrine | Suposição: 90% atendidas pela CDN (cache de 60 s) | 100 |
| Consultas de disponibilidade | Hipótese de 1 consulta por página, agregada pela CDN por SKU com até 2 s de cache e 3 s para projetar o evento | De 0 a 1.000 na origem, conforme a repetição dos SKUs |
| Busca | Suposição: 1 busca a cada 5 visualizações, sem cache | 200 |

| Serviço | Tarefa | Mínimo | Máximo | Regra de escala |
| --- | --- | --- | --- | --- |
| Gateway (Kong) | 0,5 vCPU, 1 GB | 2 | 16 | CPU acima de 60% |
| Cada BFF | 0,5 vCPU, 1 GB | 2 | 16 | CPU acima de 60% |
| Vitrine | 0,5 vCPU, 1 GB | 2 | 16 | CPU acima de 60% |
| Pedidos | 0,5 vCPU, 1 GB | 2 | 6 | CPU acima de 60% |
| Estoque | 0,5 vCPU, 1 GB | 2 | 4 | CPU acima de 60% |
| Pagamentos | 0,25 vCPU, 0,5 GB | 2 | 4 | CPU acima de 60% |
| Pós-venda (Spot só na expansão) | 0,25 vCPU, 0,5 GB | 2 | 6 | Mais de 100 mensagens na fila |

**Estimativa com e sem acerto de cache.** Supondo 90% de acerto também na disponibilidade, a Vitrine recebe 100 leituras de produto, 100 de saldo, 200 buscas e 2 conferências de preço por segundo. Com a hipótese de 100 requisições por segundo por tarefa, são 402 ÷ 100, arredondadas para 5 tarefas. Se o cache de saldo não absorver nada, a demanda sobe para 1.302 e a conta aponta 14 tarefas. O gateway recebe ainda as 12 chamadas externas de criação e consulta, enquanto as duas conferências de preço são internas.

Esta conta dimensiona um ensaio, sem garantir a capacidade da loja. Uma busca pode custar mais que uma leitura de saldo. Antes da campanha, é preciso medir o perfil misto com cache frio e quente, além das conexões de banco, do limite dos provedores e da perda de uma zona. O limite inicial de 16 tarefas também precisa dessa validação.

**Escala programada.** Aquecer o cache e antecipar a capacidade com base no ensaio. Para o cenário sem acerto no saldo, iniciar com 14 tarefas na Vitrine e no gateway e distribuir os BFFs conforme a participação de cada canal. A escala por CPU cobre variações menores. Se o atraso dos eventos e do cache passar de 5 segundos, a Vitrine deve sinalizar disponibilidade a confirmar.

## 7.5 Esteira de entrega e infraestrutura como código

**Infraestrutura como código:** rede, ECS, RDS, ElastiCache, SNS, SQS e alarmes ficam em Terraform, num repositório de infraestrutura. As funções Lambda usam AWS SAM, como o [`template.yaml`](../poc/3-implantacao/infra/template.yaml) da POC 3. Nenhum recurso é criado pelo console da AWS. Uma mudança na infraestrutura passa por *pull request* com o resultado do `terraform plan` anexado.

**Esteira por serviço (GitHub Actions):**

| Etapa | O que faz | Para se falhar? |
| --- | --- | --- |
| 1. Verificações | Lint, `import-linter` (fronteiras), gitleaks (segredos) | Sim |
| 2. Testes | Unitários, de contrato (respostas contra o `openapi.yaml`) e de integração | Sim |
| 3. Contrato | oasdiff contra o contrato publicado e Spectral com as regras da casa | Sim, se houver mudança incompatível |
| 4. Imagem | *Build* da imagem, varredura de vulnerabilidades e envio ao ECR com a *tag* do *commit* | Sim, se houver vulnerabilidade crítica |
| 5. Homologação | Implanta, roda migração e teste de fumaça | Sim |
| 6. Produção | Implantação gradual (seção 7.6) | Volta sozinha se o alarme disparar |
| 7. Conferência | Confirma que todas as réplicas estão na versão nova | Alerta o time |

## 7.6 *Rollout* e *rollback*

**Verificações de saúde:**

| Verificação | Rota | Quem usa | Se falhar |
| --- | --- | --- | --- |
| Vitalidade (*liveness*) | `/health/live`: o processo responde | *Health check* do contêiner no ECS | A tarefa é substituída |
| Prontidão (*readiness*) | `/health/ready`: o banco e o Redis respondem | *Health check* do balanceador | A tarefa sai do balanceador até ficar pronta, sem ser reiniciada |

**Estratégia por serviço:**

- **Pedidos e Pagamentos (risco alto):** implantação azul-verde com o CodeDeploy. A versão nova recebe 10% do tráfego por 5 minutos (*canary*). Se o alarme de erro (`5xx` acima de 1%) ou de latência (p95 acima de 800 ms) disparar, o tráfego volta inteiro para a versão anterior, sem ação humana.
- **Demais serviços:** atualização gradual do ECS, que sobe as tarefas novas antes de derrubar as antigas (mínimo de 100% saudáveis, máximo de 200%), com o *deployment circuit breaker* ligado: se as tarefas novas não ficarem saudáveis, o ECS volta para a versão anterior.

**Banco de dados e *rollback*:** migrações seguem o padrão expandir e contrair. Primeiro a esteira acrescenta a coluna ou tabela nova, sem remover nada. A versão nova do código usa as duas formas. Só numa implantação seguinte, depois de confirmada, a forma antiga é removida. Assim, voltar o código para a versão anterior nunca encontra um banco incompatível.

O Docker Swarm também distribuiria réplicas, mas exigiria administrar os nós e a disponibilidade dos gerentes. Com três times e sem equipe de infraestrutura, o ganho de controle não compensa esse trabalho inicial.

**Equivalência com Kubernetes (opção A da POC 3, não executada):** se a loja um dia migrar para Kubernetes (gatilho no ADR-006), os mesmos conceitos viram: `Deployment` com `replicas: 2`, `readinessProbe` em `/health/ready`, `livenessProbe` em `/health/live`, `strategy: RollingUpdate` com `maxUnavailable: 0` e `kubectl rollout undo` para voltar à versão anterior.

## 7.7 Custo, *lock-in* e os seis Rs

**Onde está o custo e como controlar:**

| Item | Como reduzir |
| --- | --- |
| Tarefas Fargate ligadas o tempo todo (mínimo de 2 por serviço) | *Savings Plan* de 1 ano para a base de tarefas que nunca desliga |
| Tarefas extras no pico | Sob demanda, só durante o pico |
| Consumidores do Pós-venda | Fargate Spot apenas para a capacidade extra; a interrupção é tolerada porque a mensagem volta para a fila |
| RDS Multi-AZ | Instâncias Graviton; réplica de leitura só se o p95 exigir |
| Transferência de dados | CDN na frente do catálogo, que também reduz a carga |
| Homologação | Desligada fora do horário comercial por uma regra programada |

O valor mensal deve ser estimado na calculadora da AWS a partir da tabela de capacidade da seção 7.4. Este documento não traz um número porque os preços mudam e um valor sem fonte não sustenta decisão. A meta é acompanhar o **custo por pedido** (custo mensal da infraestrutura dividido pelos pedidos do mês), que mostra se a infraestrutura cresce mais que o negócio.

***Lock-in*:**

| Peça | Grau de dependência da AWS | Saída, se precisar |
| --- | --- | --- |
| Código dos serviços | Baixo: Python, FastAPI e PostgreSQL rodam em qualquer lugar | Imagens de contêiner rodam em qualquer orquestrador |
| ECS Fargate | Médio: a definição da tarefa é específica | Os conceitos mapeiam para Kubernetes (seção 7.6) |
| RDS PostgreSQL | Baixo: é PostgreSQL padrão | *Dump* e restauração |
| SNS + SQS | Médio: a API é da AWS | Isolada atrás de uma interface no chassi (publicar e consumir); trocar por RabbitMQ ou Kafka muda só o adaptador |
| Cognito | Médio pela dependência do diretório | Migrar perfis e planejar a redefinição de credenciais. OIDC mantém a interface de login |

A dependência é aceita em troca de não precisar de um time de infraestrutura. Os pontos de troca estão isolados em adaptadores.

**Os seis Rs da modernização da aplicação atual:**

| Parte da aplicação atual | R | O que acontece |
| --- | --- | --- |
| Aplicação única durante a migração | Retain, depois Retire | Continua no ar atrás do gateway, perdendo rotas a cada fase do estrangulador (Parte 4), e é desligada no fim |
| Banco atual compartilhado | Replatform | Se o banco atual for compatível, migra na fase 0 para RDS PostgreSQL gerenciado, para ganhar *backup* e *failover* antes da separação |
| Catálogo e busca | Refactor | Viram a Vitrine, com o código reorganizado e busca no OpenSearch |
| Fechamento de pedido e estoque | Rebuild | Reescritos como Pedidos e Estoque, porque o modelo atual não tem SAGA, idempotência nem fronteira de dados |
| Integração com transportadora e pagamento | Refactor | O código de chamada vira plugin atrás das portas da Parte 3 |
| Relatórios administrativos antigos | Retire | Substituídos por consultas sobre os eventos (suposição: os relatórios atuais são poucos e pouco usados) |
| Integração com a contabilidade | Retain | Fora do escopo do trabalho; continua como está e passa a receber os dados por evento no futuro |

Rehost (mover a aplicação atual para máquinas virtuais na nuvem sem mudar nada) não foi escolhido: trocaria o lugar onde a aplicação roda sem resolver nenhum dos seis incidentes.

## Referências

- [POC 3](../poc/3-implantacao/) e [`template.yaml`](../poc/3-implantacao/infra/template.yaml).
- Material da disciplina, Módulo 6: padrões e decisões, caso real iFood.
- WIGGINS, Adam. *The Twelve-Factor App*. Disponível em 12factor.net.
- NIST SP 800-145, *The NIST Definition of Cloud Computing*.

## Decisão registrada

[ADR-006 — Modelo de execução](../adr/ADR-006-modelo-de-execucao.md) · [Caso iFood no material da disciplina](https://marco-mendes.github.io/arquitetura-software/modulo-6-nuvem/casos-reais/)
