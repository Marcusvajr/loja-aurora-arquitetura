# Parte 7 · Nuvem e implantação

## 7.1 Modelo de execução por serviço

O desenho representa a arquitetura de destino da [Parte 4](4-servicos-e-dados.md). Durante a migração, os módulos ainda juntos compartilham a implantação do monólito. A AWS foi escolhida porque oferece os serviços gerenciados usados nas Partes 5 e 6 (Cognito, Secrets Manager, SNS, SQS) e tem região no Brasil.

| Componente | Modelo de execução | Serviço AWS | Por que |
| --- | --- | --- | --- |
| Gateway (Kong), BFFs, Vitrine, Pedidos, Estoque, Pagamentos | Contêiner gerenciado sem servidor para administrar (PaaS de contêiner) | ECS com Fargate | Carga contínua e síncrona; sem máquina virtual para manter |
| Pós-venda (consumidores de fiscal, entrega e notificações, mais a API de cotação) | Base regular com tarefas extras interrompíveis | ECS com Fargate e Fargate Spot | A base regular atende a cotação e consome filas. A capacidade Spot adicional executa somente consumidores que toleram reentrega |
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
- **Recuperação de desastre.** Proponho cópias criptografadas em uma segunda região, sem mantê-la ativa. O objetivo é recuperar a operação em até quatro horas (RTO) e perder no máximo quinze minutos de dados (RPO). O ensaio deve restaurar as bases isoladas, recuperar a configuração e conferir a última transação de teste disponível. Antes de reabrir a venda, a equipe compara reservas e autorizações com os provedores e verifica o que falta publicar pelo outbox. Mede o RTO desde a interrupção até uma nova compra confirmada e o RPO pela diferença entre a interrupção e o último dado recuperado. Uma cópia diária isolada não atende à meta de quinze minutos. O uso de `us-east-1` no desenho depende da avaliação prévia da transferência internacional e dos controles de proteção de dados. A região principal no Brasil, sozinha, não resolve essa questão.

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

**Escopo do desenho.** O gateway também roda no Fargate. Cada serviço acessa apenas a própria base. A figura mostra um par de instâncias como exemplo e omite as filas, as funções e os caches. A tabela a seguir detalha o que acontece com os dados da Vitrine durante uma falha.

### Se a zona perdida também hospedar o cache ou a busca

A proposta usa [ElastiCache Multi-AZ](https://docs.aws.amazon.com/AmazonElastiCache/latest/dg/AutoFailover.html) com uma réplica em outra zona para cada primário e promoção automática. No [OpenSearch](https://docs.aws.amazon.com/opensearch-service/latest/developerguide/managedomains-multiaz.html), a distribuição abrange três zonas, com pelo menos uma réplica de cada fragmento do índice em zona diferente da cópia principal. As réplicas aumentam o custo e a troca de primário pode interromper chamadas em andamento.

| Falha | Como atender durante a falha | Critério para retomar |
| --- | --- | --- |
| OpenSearch sem resposta | A Vitrine suspende a busca textual e mantém páginas em cache e consultas por SKU no seu PostgreSQL. O cliente pode abrir um link direto ou concluir a compra pelo carrinho. A busca ampla não é transferida para o banco que confere o preço. | Consultar itens de referência e verificar se o índice acompanhou as atualizações do catálogo antes de liberar a busca. |
| Redis em troca de primário | A Vitrine e o gateway reconectam ao endpoint do primário. Enquanto o contador compartilhado estiver indisponível, o gateway suspende novas criações de pedido para preservar a cota da [Parte 5](5-governanca.md). As páginas públicas em cache continuam acessíveis. | Verificar a cota entre réplicas do Kong e conferir na Vitrine a conta, os itens e a validade da cotação. Se uma atualização recente se perdeu, o cliente revisa o carrinho e confirma outra cotação antes de comprar. |
| Redis e OpenSearch afetados juntos | A busca continua suspensa. Assim que o Redis volta e os dados são conferidos, a venda por SKU ou carrinho pode prosseguir mesmo com o índice indisponível. Pedidos já confirmados continuam registrados no PostgreSQL e o processamento das filas independe da busca. | Recuperar primeiro o contador, o carrinho e a cotação. Reabrir a busca por último, após conferir o índice. |

**Limite da continuidade.** Se todas as cópias do Redis ficarem indisponíveis, a pausa pode se prolongar. Conforme a [Parte 4](4-servicos-e-dados.md), o carrinho e a cotação escolhida ficam no Redis. Sem esses dados, o fechamento para antes da reserva e da cobrança.

**Reenvio após perda da resposta do POST.** Se o Redis estiver indisponível, o cliente deve aguardar a recuperação do serviço. O site e o aplicativo só liberam o reenvio depois das conferências da tabela. O reenvio usa a mesma conta, o mesmo corpo e a mesma `Idempotency-Key`. Pedidos consulta o resultado já gravado antes de iniciar outra SAGA. A pausa não reinicia o prazo de 24 horas da chave original. Se o prazo vencer, o atendimento deve verificar o pedido antes de orientar uma nova compra.

**Ensaio em homologação.** Preparar um carrinho com cotação válida, outro com cotação expirada e um pedido já confirmado. Retirar a zona do primário do Redis e interromper a busca. Medir o tempo até o primeiro fechamento por SKU com o índice ainda fora. Conferir que a cotação expirada exige nova confirmação, que o pedido repetido não gera outra autorização e que a cota é compartilhada entre duas réplicas do gateway. Repetir sem réplica do Redis disponível e verificar o bloqueio de novas compras. O ensaio ainda não foi executado.

## 7.3 Doze fatores

A tabela descreve a proposta de produção. As POCs demonstram partes dela localmente.

| Fator | Como os serviços atendem |
| --- | --- |
| I. Base de código | Um histórico versionado por serviço. Neste trabalho, as três POCs ficam no repositório da entrega |
| II. Dependências | Declaradas e com versão fixa (`requirements.txt` nas POCs) |
| III. Configuração | A POC 3 recebe buckets e tamanho por variáveis de ambiente. Em produção, os segredos da API vêm do Secrets Manager |
| IV. Serviços de apoio | Banco, Redis e filas acessados por endereço configurável; trocar o banco de homologação pelo de produção é só configuração |
| V. *Build*, *release*, execução | A esteira gera uma imagem imutável por *commit*; a *release* é imagem + configuração do ambiente |
| VI. Processos | Serviços sem estado na memória: carrinho no Redis, pedidos no PostgreSQL; qualquer réplica atende qualquer requisição |
| VII. Vínculo de porta | As APIs escutam em portas próprias (8000 e 8001 na POC 1). A função é acionada pela fila |
| VIII. Concorrência | Escala adicionando réplicas, não aumentando a máquina |
| IX. Descartabilidade | A tarefa encerra as requisições em andamento ao receber o sinal de parada. O consumidor só remove a mensagem depois de concluir o processamento |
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
| Cotações de frete | Hipótese de 3 cotações por pedido. Cada uma passa pelo gateway e pela Vitrine, que consulta o Pós-venda | 6 |
| Visualizações de produto | 60 mil por minuto (C1) | 1.000 na CDN |
| Visualizações que chegam à Vitrine | Suposição: 90% atendidas pela CDN (cache de 60 s) | 100 |
| Consultas de disponibilidade | Hipótese de 1 consulta por página, agregada pela CDN por SKU com até 2 s de cache e 3 s para projetar o evento | De 0 a 1.000 na origem, conforme a repetição dos SKUs |
| Busca | Suposição: 1 busca a cada 5 visualizações, sem cache | 200 |

| Serviço | Tarefa | Mínimo | Máximo | Regra de escala |
| --- | --- | --- | --- | --- |
| Gateway (Kong) | 0,5 vCPU, 1 GB | 2 | 24 | CPU acima de 60% |
| Cada BFF | 0,5 vCPU, 1 GB | 2 | 24 | CPU acima de 60% |
| Vitrine | 0,5 vCPU, 1 GB | 2 | 24 | CPU acima de 60% |
| Pedidos | 0,5 vCPU, 1 GB | 2 | 6 | CPU acima de 60% |
| Estoque | 0,5 vCPU, 1 GB | 2 | 4 | CPU acima de 60% |
| Pagamentos | 0,25 vCPU, 0,5 GB | 2 | 4 | CPU acima de 60% |
| Pós-venda | 0,25 vCPU, 0,5 GB | 2 | 6 | CPU acima de 60% na base regular. Ampliar só os consumidores se a fila passar de 100 mensagens |

**Carga por componente.** Considerei uma chamada à origem por consulta de produto ou saldo que escapar do cache, uma por busca e uma por cotação de frete. O gateway recebe ainda 2 criações e 10 consultas de pedido por segundo. As 2 conferências de preço e frete feitas por Pedidos chegam diretamente à Vitrine. Por isso, a conta evita somar as chamadas internas ao tráfego de entrada.

| Acerto na CDN para produto e saldo | Vitrine, em requisições/s | Gateway, em requisições/s | Tarefas por componente |
| --- | --- | --- | --- |
| 90% nos dois | 100 + 100 + 200 + 6 + 2 = 408 | 100 + 100 + 200 + 6 + 12 = 418 | 5 |
| 90% no produto e 0% no saldo | 100 + 1.000 + 200 + 6 + 2 = 1.308 | 100 + 1.000 + 200 + 6 + 12 = 1.318 | 14 |
| Cache frio nos dois | 1.000 + 1.000 + 200 + 6 + 2 = 2.208 | 1.000 + 1.000 + 200 + 6 + 12 = 2.218 | 23 |

A conta divide a carga de cada componente por **100 requisições/s por tarefa**, com arredondamento para cima. Essa vazão é uma hipótese para planejar o ensaio. Uma busca pode consumir mais CPU que uma consulta de saldo. Os limites de tarefas e os gatilhos também são hipóteses. A tabela mostra a demanda da Vitrine e do gateway. Os BFFs são dimensionados separadamente a seguir.

**Perda de uma zona.** Com 14 tarefas distribuídas em 5, 5 e 4, a perda de uma das maiores zonas deixa 9. Para sustentar 14 após a falha, o cenário com acerto de 90% em produto e 0% em saldo requer 21 tarefas na Vitrine e outras 21 no gateway, com 7 de cada por zona. O teto proposto de 24 permite essa antecipação. Com o limite de 16, uma distribuição em 6, 5 e 5 deixaria apenas 10 no pior caso. A expansão precisa ser antecipada, pois a escala reativa leva tempo.

Se os dois caches estiverem frios durante a perda de uma zona, o limite de 24 tarefas por componente é insuficiente. Restam apenas 16 disponíveis. Para priorizar o fechamento, a equipe deve aquecer o catálogo, limitar buscas se necessário e sinalizar o saldo como pendente de confirmação se a projeção e o cache ultrapassarem 5 s. A reserva continua no Estoque. Se o ensaio exigir manter as 23 tarefas após a falha, serão necessárias pelo menos 35 antes dela, distribuídas em 12, 12 e 11, ou uma vazão maior comprovada por medição.

**Carga dos BFFs.** Para o mesmo cenário de 1.318 requisições/s no gateway, usei uma hipótese conservadora. Destinei todo o volume aos dois BFFs, com 60% para o Web e 40% para o Móvel. Nas [rotas propostas](5-governanca.md), o atendimento usa o BFF Web. Marketplace e coletores acessam as APIs pelo gateway sem passar pelos BFFs. No ensaio, medir essas parcelas separadamente e substituir a divisão estimada. As chamadas dos BFFs já passaram pelo gateway e não entram de novo na soma de entrada.

| Componente | Requisições/s | Tarefas necessárias após a falha | Por zona antes da falha | Total antes da falha |
| --- | --- | --- | --- | --- |
| Gateway | 1.318 | 14 | 7 | 21 |
| Vitrine | 1.308 | 14 | 7 | 21 |
| BFF Web | 1.318 × 60% = 790,8 | 8 | 4 | 12 |
| BFF Móvel | 1.318 × 40% = 527,2 | 6 | 3 | 9 |

Para distribuir a carga igualmente nas três zonas, cada uma recebe metade do mínimo necessário após a falha, arredondada para cima. Com as três zonas ativas, são **63 tarefas nesses quatro componentes**. Com duas, restam 42. O cálculo pressupõe a mesma vazão de 100 requisições/s por tarefa nos BFFs e precisa considerar o custo de agregar respostas. Se o tráfego se concentrar no aplicativo, as seis tarefas móveis restantes serão insuficientes. Com 100% da carga nesse canal, o BFF Móvel precisaria de 21 tarefas antes da perda de zona.

**Como validar.** Em homologação, repetir os três perfis com 120 pedidos por minuto durante 60 minutos e registrar a taxa real de acerto na CDN. Conferir o [cenário C1](1-contexto-e-qualidade.md) com p95 até 300 ms na página de produto, até 800 ms no registro do pedido e no máximo 0,5% de respostas 5xx. Acompanhar também conexões ao banco, fila, tempo da cotação e limites do provedor. Em rodadas separadas, retirar uma zona com a divisão 60/40 e repetir com a procura concentrada em cada canal. Medir o p95 e a taxa de erros por BFF até a reposição das tarefas. Registrar também o tempo de recuperação dos dados conforme a seção 7.2. A meta mensal da [Parte 5](5-governanca.md) usa outra janela de medição.

## 7.5 Esteira de entrega e infraestrutura como código

O [template SAM da POC 3](../poc/3-implantacao/infra/template.yaml) descreve os dois buckets, a permissão para o S3 enviar à fila, a fila de entrada, a DLQ, a função e o alarme. Esses recursos pertencem à mesma pilha. Na proposta, o Terraform administra a rede, o ECS, os bancos, o cache, as filas de negócio da Parte 6 e seus alarmes. A separação evita que duas ferramentas tentem alterar o mesmo recurso.

A esteira abaixo é uma proposta para GitHub Actions. Este repositório inclui o [verificador local](../verificar.py) e o SAM da função. A rede, o ambiente de produção e a esteira ainda dependem de implantação.

| Etapa | Contêineres | Função de miniaturas |
| --- | --- | --- |
| Revisão | Exigir revisão do time indicado no `CODEOWNERS`, conferir o `terraform plan` e validar dono, plantão e SLO no `catalog-info.yaml` | Conferir responsável, permissões, filas e buckets. Validar o SAM com `cfn-lint` |
| Código e dependências | Rodar o lint, o `import-linter` para as fronteiras e camadas da [Parte 2](2-estilo-e-estrutura.md) e o Gitleaks para segredos | Rodar o lint e o Gitleaks e verificar as dependências do pacote da função |
| Contratos | Aplicar Spectral e oasdiff ao OpenAPI e comparar os esquemas dos eventos com a versão publicada, conforme a [Parte 3](3-apis-e-integracoes.md) e a [Parte 6](6-eventos.md) | Conferir o formato das notificações do S3 e a resposta de falha parcial do lote SQS |
| Testes | Executar testes de unidade, contrato e integração, incluindo respostas da API contra o OpenAPI | Rodar os testes com Moto, incluindo o lote misto, a reentrega e a DLQ |
| Empacotamento | Verificar vulnerabilidades da imagem, publicar no ECR e registrar o identificador imutável (*digest*) | Usar `sam build --use-container` para empacotar o Pillow em Linux compatível com o Python 3.12 da função. Guardar o pacote por versão |
| Homologação | Aplicar primeiro mudanças compatíveis no banco, atualizar o serviço e testar as rotas | Conferir as mudanças da pilha com `Ambiente=homologacao`. Enviar uma foto válida e uma inválida e acompanhar a fila |
| Produção | Promover a mesma imagem e acompanhar erros e latência por versão | Promover o mesmo pacote com `Ambiente=producao` e conferir o alias, a saída WebP e o atraso da fila |
| Conferência final | Conferir em todas as réplicas de cada serviço a imagem e a configuração aprovadas. Repetir a verificação após uma reversão | Conferir se o alias `ativa` aponta para a versão aprovada e se o mapeamento da fila usa esse alias |

Falhas de verificação, segredos expostos, vulnerabilidades críticas ou mudanças incompatíveis interrompem a promoção. A identidade usada pela esteira deve ter acesso somente ao ambiente da etapa. O time registra a versão anterior antes da troca para poder voltar sem refazer o pacote.

**Como detectar uma réplica desatualizada.** O [ADR-004](../adr/ADR-004-politicas-no-gateway.md) aplica a lição da Knight Capital. Uma chamada bem-sucedida pelo balanceador pode esconder uma réplica antiga. A esteira deve verificar cada tarefa diretamente.

1. Registrar para cada serviço o commit, o *digest* da imagem e a versão da configuração aprovada. Para o Kong, incluir a identificação da configuração declarativa efetivamente carregada.
2. Durante a troca, comparar cada tarefa com a versão prevista para seu grupo, estável ou em teste. Se uma tarefa estiver fora dos grupos previstos ou executar a versão errada, suspender a promoção.
3. Após retirar a versão antiga, comparar a quantidade desejada com as tarefas saudáveis e conferir a versão de **todas as réplicas ativas** do serviço, incluindo consumidores sem balanceador. Uma tarefa ausente, sem resposta ou divergente impede concluir a entrega.
4. Guardar no histórico da esteira a identificação de cada tarefa, zona, versões esperadas e observadas e resultado. Se a divergência persistir, alertar o time responsável, voltar à versão estável e repetir a conferência usando essa versão como referência.

Em homologação, manter uma réplica do Kong com configuração antiga e imagem correta. A promoção deve parar, identificar a tarefa divergente e só terminar quando todas aplicarem a política aprovada. Esse controle é proposto para a esteira de produção e complementa as verificações da [Parte 5](5-governanca.md).

## 7.6 *Rollout* e *rollback*

**Verificações de saúde no ECS**

| Verificação proposta | Quem usa | Decisão |
| --- | --- | --- |
| `/health/live` responde se o processo está funcionando | Verificação do contêiner essencial | Uma falha persistente leva à substituição da tarefa |
| `/health/ready` confirma que a aplicação terminou de iniciar e pode aceitar tráfego | Balanceador das APIs | O alvo com falha deixa de receber tráfego quando há alternativas saudáveis. Passado o período de tolerância inicial, o ECS também pode substituir a tarefa |
| Consulta de diagnóstico ao banco e ao cache | Monitoramento interno | Alertar o time e identificar a dependência afetada. Uma queda compartilhada não deve provocar a troca de todas as réplicas |

O período inicial de tolerância precisa acompanhar o tempo de inicialização medido em homologação. Se uma dependência obrigatória falhar durante a operação, a API aplica os prazos e erros da [Parte 3](3-apis-e-integracoes.md).

**Como liberar e reverter uma versão**

- **Pedidos e Pagamentos.** Na estratégia azul-verde, o CodeDeploy envia primeiro 10% do tráfego à versão nova de cada serviço. A proposta é configurar reversão automática se a taxa de 5xx da nova versão superar 0,5% ou se o p95 do POST de pedidos passar de 800 ms. Ensaiar os alarmes com tráfego sintético em homologação e confirmar a saúde dos dois grupos antes da troca.
- **Outras tarefas do ECS.** Atualização gradual com mínimo de 100% de tarefas saudáveis e máximo de 200% em execução. Se a nova versão não estabilizar, o disjuntor de implantação reverte para a última versão estável. As cotas e os endereços disponíveis precisam comportar as tarefas extras durante a troca.
- **Miniaturas.** A fila invoca o alias `ativa` da Lambda. Em homologação, verificar o nome da chave, a proporção da foto, o tipo WebP e o tratamento de arquivo corrompido. Em produção, acompanhar falhas por mensagem nos logs, idade da fila e DLQ. Uma nova mensagem na DLQ pode indicar uma foto inválida. Antes de reverter, comparar uma foto conhecida com a versão anterior. Se a regressão for confirmada, pausar o consumo, reimplantar a versão estável com sua configuração, conferir o alias e retomar a fila. A reversão do código não desfaz objetos já gravados. Reprocessar apenas os originais afetados e atualizar as referências do catálogo.

**Quanto tempo observar os 10%.** No pico, a nova versão de Pedidos receberia cerca de 60 pedidos em 5 minutos (120 por minuto × 10% × 5). Um erro em 60 já representa 1,67%. Com os 3 mil pedidos diários distribuídos uniformemente, a mesma janela teria cerca de 1 pedido (3.000 ÷ 1.440 × 10% × 5). Essa média serve para estimar o volume. O movimento real varia por horário.

Fora do pico, a equipe deve escolher uma [janela mais longa no CodeDeploy](https://docs.aws.amazon.com/codedeploy/latest/userguide/deployment-configurations.html) antes de iniciar a implantação, com base no tráfego recente de cada serviço. Por exemplo, a 40 pedidos por minuto, seriam necessários 15 minutos para observar cerca de 60 pedidos na versão nova. Esse volume serve para comparar as janelas e ainda é pequeno para avaliar o p95. Se a amostra for insuficiente, a esteira deve interromper a implantação antes da transferência automática dos 90% restantes e reagendar para um horário de maior movimento.

**Banco de dados.** Primeiro acrescentar as colunas novas e manter as antigas. Só remover estruturas após migrar os dados, verificar os consumidores e encerrar a janela de reversão. Depois da remoção, voltar apenas a imagem antiga pode deixar a aplicação incompatível com o banco.

O Docker Swarm também distribuiria réplicas, mas exigiria administrar os nós e a disponibilidade dos gerentes. Com três times e sem equipe de infraestrutura, o ganho de controle não compensa esse trabalho inicial.

**Alternativa com Kubernetes.** Caso a equipe adote Kubernetes, a opção A usaria um `Deployment` com duas réplicas, `readinessProbe` e `livenessProbe` nas rotas da tabela. A atualização usaria `RollingUpdate` com `maxUnavailable: 0` e a reversão seria feita com `kubectl rollout undo`. A [POC 3](../poc/3-implantacao/) executa a opção B com função e fila.

## 7.7 Custo, *lock-in* e os seis Rs

**Custo de operação**

| Item | Como reduzir |
| --- | --- |
| Tarefas Fargate ligadas o tempo todo (mínimo de 2 por serviço) | Comparar a base medida com um plano de desconto de um ano antes de assumir compromisso |
| Tarefas extras no pico | Sob demanda, só durante o pico |
| Consumidores do Pós-venda | Fargate Spot apenas para a capacidade extra; a interrupção é tolerada porque a mensagem volta para a fila |
| RDS Multi-AZ | Instâncias Graviton; réplica de leitura só se o p95 exigir |
| Transferência de dados | CDN na frente do catálogo, que também reduz a carga |
| Homologação | Reduzir tarefas fora do horário de uso e contabilizar armazenamento e serviços que continuam ativos |

**Estimativa de consumo.** Em 30 dias com duas tarefas por componente, Kong, os dois BFFs, Vitrine, Pedidos e Estoque somam 12 tarefas de 0,5 vCPU e 1 GB. Pagamentos e Pós-venda acrescentam 4 de 0,25 vCPU e 0,5 GB. A base de 16 tarefas equivale a 7 vCPUs e 14 GB. Em 720 horas, são **5.040 vCPU-h e 10.080 GB-h**. No cenário de campanha da seção 7.4, gateway, Vitrine e os dois BFFs passam de 8 para 63 tarefas. Mantendo os demais serviços no mínimo, a loja passa de 16 para 71 tarefas. Uma hora nesse patamar acrescenta 55 tarefas de 0,5 vCPU e 1 GB à base, o equivalente a 27,5 vCPU-h e 55 GB-h adicionais.

Para orçar em São Paulo, aplicar os preços por vCPU-h e GB-h da [calculadora da AWS](https://calculator.aws/) e acrescentar banco, cache, busca, rede, balanceadores, armazenamento, filas, funções e observabilidade. O custo por pedido divide esse total pelos pedidos do mesmo período. Com a média do enunciado, seriam 90 mil pedidos em 30 dias. É uma estimativa de consumo, sem cotação em reais ou medição de produção.

**Dependência do provedor (*lock-in*)**

| Peça | Grau de dependência da AWS | Saída, se precisar |
| --- | --- | --- |
| Código dos serviços | Baixo: Python, FastAPI e PostgreSQL rodam em qualquer lugar | Imagens de contêiner rodam em qualquer orquestrador |
| ECS Fargate | Médio: a definição da tarefa é específica | Os conceitos mapeiam para Kubernetes (seção 7.6) |
| RDS PostgreSQL | Baixo: é PostgreSQL padrão | *Dump* e restauração |
| SNS + SQS | Médio: a API é da AWS | Adaptar publicação e consumo e validar novamente ordem, duplicatas, retenção e DLQ |
| Lambda, S3 e SAM | Médio pelo evento S3, lote SQS e formato da pilha | Reaproveitar a conversão com Pillow e substituir o adaptador de eventos, o acesso a objetos e a implantação |
| Cognito | Médio pela dependência do diretório | Migrar perfis e planejar a redefinição de credenciais. OIDC mantém a interface de login |

A dependência é aceita em troca de não precisar de um time de infraestrutura. Os pontos de troca estão isolados em adaptadores.

**Os seis Rs da modernização da aplicação atual**

| Parte da aplicação atual | R | O que acontece |
| --- | --- | --- |
| Aplicação única durante a migração | Retain, depois Retire | Continua no ar atrás do gateway, perdendo rotas a cada fase do estrangulador (Parte 4), e é desligada no fim |
| Banco atual compartilhado | Replatform | Se o banco atual for compatível, migra na fase 0 para RDS PostgreSQL gerenciado, para ganhar *backup* e *failover* antes da separação |
| Catálogo e busca | Refactor | Viram a Vitrine, com o código reorganizado e busca no OpenSearch |
| Fechamento de pedido e estoque | Rebuild | Reescritos como Pedidos e Estoque, porque o modelo atual não tem SAGA, idempotência nem fronteira de dados |
| Integração com transportadora e pagamento | Refactor | O código de chamada vira plugin atrás das portas da Parte 3 |
| Relatórios administrativos antigos | Retire | Substituídos por consultas sobre os eventos (suposição: os relatórios atuais são poucos e pouco usados) |
| Integração com a contabilidade | Retain | Fora do escopo do trabalho; continua como está e passa a receber os dados por evento no futuro |

A alternativa *Rehost* levaria a aplicação inteira para máquinas virtuais sem mudar o código. Isso manteria a disputa entre busca e pedidos pelo mesmo banco no pico da Black Friday, motivo para descartar essa opção.

## Referências

- [POC 3](../poc/3-implantacao/) e [`template.yaml`](../poc/3-implantacao/infra/template.yaml).
- Marco Mendes. [Módulo 6, padrões e decisões](https://marco-mendes.github.io/arquitetura-software/modulo-6-nuvem/padroes-e-decisoes/).
- AWS. [Balanceamento e verificação de saúde no ECS](https://docs.aws.amazon.com/AmazonECS/latest/developerguide/alb.html) e [configurações de implantação do CodeDeploy](https://docs.aws.amazon.com/codedeploy/latest/userguide/deployment-configurations.html).
- AWS. [Limites de concorrência do SQS com Lambda](https://docs.aws.amazon.com/lambda/latest/dg/services-sqs-scaling.html) e [tratamento de falhas por mensagem](https://docs.aws.amazon.com/lambda/latest/dg/services-sqs-errorhandling.html).
- WIGGINS, Adam. *The Twelve-Factor App*. Disponível em 12factor.net.
- NIST SP 800-145, *The NIST Definition of Cloud Computing*.

## Decisão registrada

[ADR-006 — Modelo de execução](../adr/ADR-006-modelo-de-execucao.md) · [Caso iFood no material da disciplina](https://marco-mendes.github.io/arquitetura-software/modulo-6-nuvem/casos-reais/)
