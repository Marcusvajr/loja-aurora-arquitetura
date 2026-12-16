# Parte 7 · Nuvem e implantação

Esta parte define onde e como cada serviço roda, em que região e zonas, como os serviços seguem os doze fatores, a capacidade para o pico de 120 pedidos por minuto, a esteira de entrega com infraestrutura como código, o *rollout* e o *rollback*, e o custo, o *lock-in* e o plano de modernização pelos seis Rs. Os cenários guias são C1 (pico) e C4 (implantar sem coordenar com outros times).

## 7.1 Modelo de execução por serviço

A AWS foi escolhida como provedor porque oferece os serviços gerenciados usados nas Partes 5 e 6 (Cognito, Secrets Manager, SNS, SQS) e tem região no Brasil.

| Componente | Modelo de execução | Serviço AWS | Por que |
| --- | --- | --- | --- |
| Gateway (Kong), BFFs, Vitrine, Pedidos, Estoque, Pagamentos | Contêiner gerenciado sem servidor para administrar (PaaS de contêiner) | ECS com Fargate | Carga contínua e síncrona; sem máquina virtual para manter |
| Consumidores do Pós-venda (fiscal, entrega, notificações) | Contêiner que lê filas, com capacidade *spot* | ECS com Fargate Spot | Carga assíncrona: se a tarefa for interrompida, a mensagem volta para a fila |
| Geração de miniaturas, importação do catálogo | Função acionada por evento (FaaS) | Lambda | Carga rara e em rajadas: paga só quando roda ([POC 3](../poc/3-implantacao/)) |
| Bancos relacionais | Banco gerenciado (PaaS) | RDS PostgreSQL Multi-AZ | *Backup*, *failover* e atualização feitos pelo provedor |
| Busca | Gerenciado | OpenSearch Service | Busca textual do catálogo |
| Carrinho, cache e contador de limite de tráfego | Gerenciado | ElastiCache (Redis) | Dados temporários com acesso rápido |
| Mensageria | Sem servidor | SNS + SQS | ADR-005 |
| Identidade dos clientes | SaaS | Cognito | OAuth 2.0 e OIDC prontos (Parte 5) |
| Páginas e imagens do catálogo | CDN | CloudFront + S3 | Absorve a maior parte das 60 mil visualizações por minuto (C1) |

A decisão de usar ECS com Fargate e Lambda, em vez de Kubernetes ou máquinas virtuais, está no [ADR-006](../adr/ADR-006-modelo-de-execucao.md).

## 7.2 Regiões e zonas

- **Região principal:** São Paulo (`sa-east-1`). Os clientes estão no Brasil, o que dá menor latência, e mantém os dados pessoais no país, o que simplifica a conversa sobre LGPD. A LGPD não proíbe transferência internacional, mas manter os dados aqui evita esse tema.
- **Zonas:** todos os serviços rodam em pelo menos 2 réplicas, distribuídas em 3 zonas de disponibilidade. Os bancos RDS usam Multi-AZ, com réplica síncrona em outra zona e *failover* automático. A queda de uma zona inteira não para a venda.
- **Recuperação de desastre:** sem segunda região ativa. Cópias de *backup* dos bancos e da configuração vão para uma segunda região (`us-east-1`) a cada 15 minutos. Se a região de São Paulo inteira cair, a meta é voltar em até 4 horas (RTO) perdendo no máximo 15 minutos de dados (RPO). Uma arquitetura ativa-ativa em duas regiões, como a da Netflix, custaria o dobro em infraestrutura e exigiria replicação de dados entre regiões, o que não se justifica para o porte da loja.

```mermaid
flowchart TB
    usuarios["Clientes, marketplace e coletores"] --> cf["CloudFront (CDN)"]
    cf --> alb["Balanceador (ALB)"]
    subgraph regiao["Região sa-east-1"]
        alb
        subgraph az1["Zona A"]
            t1["Tarefas Fargate<br/>(1 réplica de cada serviço)"]
            db1[("RDS principal")]
        end
        subgraph az2["Zona B"]
            t2["Tarefas Fargate<br/>(1 réplica de cada serviço)"]
            db2[("RDS em espera")]
        end
        subgraph az3["Zona C"]
            t3["Tarefas extras no pico"]
        end
        gerenciados["SNS · SQS · Lambda · ElastiCache · OpenSearch<br/>(multi-zona pelo provedor)"]
    end
    alb --> t1
    alb --> t2
    alb --> t3
    db1 -. replicação síncrona .-> db2
    regiao -. backup a cada 15 min .-> dr[("Região us-east-1<br/>só backups")]
```

**Texto alternativo:** diagrama de implantação. Os usuários chegam pela CDN ao balanceador na região de São Paulo. O balanceador distribui para tarefas Fargate nas zonas A, B e C. O banco principal fica na zona A, com réplica síncrona em espera na zona B. Os serviços gerenciados são multi-zona. Os backups vão para a região us-east-1.

*Figura 1 — Implantação em uma região com três zonas. Fonte: autor.*

**Leitura textual da figura:** o tráfego entra pela CDN e chega ao balanceador da região de São Paulo. Cada serviço tem uma réplica na zona A e outra na zona B, e no pico ganha réplicas extras, inclusive na zona C. O banco principal fica na zona A e replica de forma síncrona para um banco em espera na zona B, que assume se a zona A cair. SNS, SQS, Lambda, Redis e OpenSearch já são distribuídos entre zonas pelo provedor. Uma cópia dos *backups* vai para outra região, usada só em desastre.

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
| Chamadas internas do fechamento | 3 chamadas por pedido (reservar, autorizar, eventualmente liberar) | 6 |
| Visualizações de produto | 60 mil por minuto (C1) | 1.000 na CDN |
| Visualizações que chegam à Vitrine | Suposição: 90% atendidas pela CDN (cache de 60 s) | 100 |
| Busca | Suposição: 1 busca a cada 5 visualizações, sem cache | 200 |

| Serviço | Tarefa | Mínimo | Máximo | Regra de escala |
| --- | --- | --- | --- | --- |
| Gateway (Kong) | 0,5 vCPU, 1 GB | 2 | 6 | CPU acima de 60% |
| Vitrine | 0,5 vCPU, 1 GB | 2 | 10 | CPU acima de 60% |
| Pedidos | 0,5 vCPU, 1 GB | 2 | 6 | CPU acima de 60% |
| Estoque | 0,5 vCPU, 1 GB | 2 | 4 | CPU acima de 60% |
| Pagamentos | 0,25 vCPU, 0,5 GB | 2 | 4 | CPU acima de 60% |
| Pós-venda (Fargate Spot) | 0,25 vCPU, 0,5 GB | 1 | 6 | Mais de 100 mensagens na fila |

**Suposição de vazão por tarefa:** 100 requisições por segundo para uma tarefa de 0,5 vCPU servindo leitura com cache. Com essa suposição, a Vitrine precisa de 3 tarefas no pico, e o máximo de 10 dá uma folga de mais de 3 vezes. O volume do fechamento (menos de 20 requisições por segundo somando tudo) cabe no mínimo de 2 réplicas, que existe para alta disponibilidade e não por carga.

**Escala programada:** na véspera da Black Friday, uma regra programada sobe os mínimos para a metade do máximo. A escala automática reage em minutos, e um pico súbito na abertura da promoção não pode esperar esse tempo.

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

**Equivalência com Kubernetes (opção A da POC 3, não executada):** se a loja um dia migrar para Kubernetes (gatilho no ADR-006), os mesmos conceitos viram: `Deployment` com `replicas: 2`, `readinessProbe` em `/health/ready`, `livenessProbe` em `/health/live`, `strategy: RollingUpdate` com `maxUnavailable: 0` e `kubectl rollout undo` para voltar à versão anterior.

## 7.7 Custo, *lock-in* e os seis Rs

**Onde está o custo e como controlar:**

| Item | Como reduzir |
| --- | --- |
| Tarefas Fargate ligadas o tempo todo (mínimo de 2 por serviço) | *Savings Plan* de 1 ano para a base de tarefas que nunca desliga |
| Tarefas extras no pico | Sob demanda, só durante o pico |
| Consumidores do Pós-venda | Fargate Spot, com desconto grande; a interrupção é tolerada porque a mensagem volta para a fila |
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
| Cognito | Médio: usuários e senhas ficam lá | Exportação de usuários; o padrão OIDC é o mesmo em outros provedores |

A dependência é aceita em troca de não precisar de um time de infraestrutura. Os pontos de troca estão isolados em adaptadores.

**Os seis Rs da modernização da aplicação atual:**

| Parte da aplicação atual | R | O que acontece |
| --- | --- | --- |
| Aplicação única durante a migração | Retain, depois Retire | Continua no ar atrás do gateway, perdendo rotas a cada fase do estrangulador (Parte 4), e é desligada no fim |
| Banco atual compartilhado | Replatform | Na fase 0, migra para RDS PostgreSQL gerenciado, sem mudar o código, para ganhar *backup* e *failover* antes da separação |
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
