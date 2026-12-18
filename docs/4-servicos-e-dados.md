# Parte 4 · Serviços e dados

## 4.1 *Bounded contexts*

Cada contexto tem um modelo e um vocabulário próprios. A mesma palavra pode significar coisas diferentes em contextos diferentes, e isso é esperado.

| Contexto | Responsabilidade | O que "produto" ou "item" significa aqui |
| --- | --- | --- |
| Catálogo | Descrição, preço de vitrine, fotos, busca | Produto com nome, descrição, fotos e categoria |
| Carrinho | Itens escolhidos antes da compra | Item com quantidade e preço do momento |
| Pedidos | Fechamento, situação do pedido, orquestração da SAGA | Item vendido, com preço congelado |
| Estoque | Saldo, reserva e baixa por SKU | SKU com saldo disponível e reservado |
| Pagamentos | Autorização, captura e estorno no provedor | Não conhece produto, só valor e pedido |
| Entrega | Frete, coleta e rastreio | Volume com peso e dimensões |
| Fiscal | Emissão e cancelamento de NF-e | Item com NCM e tributos |
| Notificações | E-mail e *push* para o cliente | Não conhece produto, só o pedido e o modelo de mensagem |
| Clientes (apoio) | Cadastro e dados pessoais (LGPD) | Não se aplica |

## 4.2 Da estrutura modular para os serviços

O [ADR-001](../adr/ADR-001-estilo-inicial.md) começou com um monólito modular e definiu quando revisar. A análise das forças mostra três motivos, entre incidentes observados e hipóteses de carga para separar algumas partes, e nenhum motivo para separar todas:

1. **Escala muito diferente.** Pela hipótese de C1, o catálogo receberia 60 mil visualizações por minuto, contra 120 pedidos por minuto (Parte 1, C1). Escalar tudo junto para atender o catálogo desperdiça recursos e mantém o risco de disputa do I1.
2. **Falha isolada.** O incidente I4 mostrou que um problema numa integração externa parou a compra. A Entrega e o Fiscal precisam poder ficar lentos ou fora do ar sem derrubar o fechamento.
3. **Consistência forte só onde precisa.** A reserva de estoque precisa de consistência forte (C2). A vitrine pode mostrar um saldo com alguns segundos de atraso.

A decisão é ter **cinco serviços de negócio**, mais próximas de macrosserviços do que de microsserviços. Ela está no [ADR-003](../adr/ADR-003-decomposicao-em-servicos.md), que substitui o ADR-001 na parte de implantação.

| Unidade | Contextos que reúne | Time dono | Por que fica separada |
| --- | --- | --- | --- |
| Vitrine | Catálogo, Carrinho, Importação | Vitrine | Escala de leitura muito maior que o resto (C1) |
| Pedidos | Pedidos e orquestrador da SAGA | Pedidos | Coração da venda; implanta sem depender dos outros times |
| Estoque | Estoque | Operações | Dono da consistência forte da reserva (C2) |
| Pagamentos | Pagamentos (adaptadores do provedor) | Pedidos | Isola a integração com dados financeiros e o disjuntor do provedor |
| Pós-venda | Entrega, Fiscal, Notificações | Operações | Reage a eventos; pode atrasar sem parar a venda (C6) |

O cadastro de Clientes fica no legado até a última fase. Depois, passa a ser um módulo de apoio em Pedidos, com tabelas e acesso próprios. Os cinco serviços representam a divisão de negócio. Gateway, BFFs e funções de apoio também têm implantação própria.

### Diagrama de contêineres

```mermaid
flowchart TB
    accTitle: Serviços e dados da Loja Aurora
    accDescr: Pedidos valida o preço com a Vitrine, reserva no Estoque, solicita autorização a Pagamentos e avisa o Pós-venda por evento.
    canais["Site e aplicativo"] --> cdn["CDN"]
    parceiro["Marketplace"] --> gw
    coletores["Coletores do CD"] --> gw
    gw -->|"movimentação do CD"| est
    cdn --> gw["Gateway (Kong)"]
    gw --> bffw["BFF Web"]
    gw --> bffm["BFF Móvel"]
    gw --> vit
    gw --> ped
    bffw --> vit
    bffw --> ped
    bffm --> vit
    bffm --> ped

    subgraph aurora["Backend Loja Aurora"]
        vit["Vitrine (catálogo, carrinho, importação)"]
        ped["Pedidos (API + orquestrador SAGA)"]
        est["Estoque"]
        pag["Pagamentos"]
        pos["Pós-venda (entrega, fiscal, notificações)"]
        topico[["Tópicos de eventos (SNS + SQS)"]]
        dbv[("OpenSearch, PostgreSQL e Redis")]
        dbp[("PostgreSQL de Pedidos com outbox")]
        dbe[("PostgreSQL Estoque")]
        dbpag[("PostgreSQL Pagamentos")]
        dbpos[("PostgreSQL Pós-venda")]
    end

    ped -->|"validar preço"| vit
    ped -->|"HTTP: reservar / liberar"| est
    ped -->|"HTTP: autorizar / estornar"| pag
    ped -->|"PedidoConfirmado"| topico
    est -->|"EstoqueAlterado"| topico
    topico --> pos
    topico --> vit
    vit --- dbv
    ped --- dbp
    est --- dbe
    pag --- dbpag
    pos --- dbpos
    pag --> provedor["Provedor de pagamento"]
    pos --> transp["Transportadora"]
    pos --> nfe["Emissor de NF-e"]
```

*Figura 1 — Contêineres do backend da Loja Aurora. Fonte: projeto Loja Aurora.*

**Leitura textual da figura:** a CDN armazena o conteúdo público do catálogo. Parceiros e coletores chegam ao gateway pelo canal com mTLS. O gateway manda o site para o BFF Web, o aplicativo para o BFF Móvel, o marketplace para Vitrine e Pedidos e os coletores para Estoque. No fechamento, Pedidos coordena as chamadas síncronas: confere a cotação com a Vitrine, pede reserva e liberação ao Estoque e autorização e estorno a Pagamentos. Quando o pedido é confirmado, Pedidos publica o evento no tópico. O Estoque publica um evento quando o saldo muda. O Pós-venda consome os eventos de pedido, e a Vitrine consome os de estoque para atualizar a disponibilidade exibida. Cada serviço tem o próprio banco. Só Pagamentos e Pós-venda falam com sistemas externos.

## 4.3 Dono de cada dado e persistência

| Dado | Dono | Banco | Quem mais usa e como |
| --- | --- | --- | --- |
| Produto, preço de vitrine, fotos | Vitrine | PostgreSQL (fonte) + OpenSearch (busca) | Pedidos recebe o preço no corpo do pedido e confere com a Vitrine por API |
| Carrinho | Vitrine | Redis com expiração de 7 dias | Ninguém |
| Pedido, itens, situação, passos da SAGA, outbox | Pedidos | PostgreSQL | Pós-venda recebe por evento; atendimento consulta por API |
| Chaves de idempotência | Pedidos | PostgreSQL, guardadas por 24 h | Ninguém |
| Saldo e reservas por SKU | Estoque | PostgreSQL | Vitrine mantém uma cópia de leitura atualizada por evento (CQRS) |
| Referência da transação e resultado da autorização | Pagamentos | PostgreSQL | Pedidos recebe o código na resposta |
| Notas fiscais, entregas, notificações enviadas, *inbox* | Pós-venda | PostgreSQL | Atendimento consulta por API |
| Dados pessoais (nome, CPF, e-mail, endereço) | Clientes em Pedidos após a migração | PostgreSQL com criptografia em repouso | Fiscal e Notificações consultam por API com escopo próprio; os eventos não carregam esses dados (LGPD) |

**Regra:** nenhum serviço lê o banco de outro. Cada serviço tem usuário de banco próprio, com acesso só ao seu esquema. A persistência poliglota fica restrita a onde a forma de acesso pede: OpenSearch para busca textual e Redis para carrinho e cache. Os demais dados usam PostgreSQL para reduzir a variedade de bancos que os três times precisam administrar.

**Última unidade.** Em produção, Estoque executa `UPDATE saldos SET disponivel = disponivel - :q WHERE sku = :sku AND disponivel >= :q` para cada item, em ordem de SKU, na mesma transação que registra a reserva única por pedido. Se qualquer atualização afetar zero linhas, desfaz a transação inteira. O teste local usa uma trava em memória e não mede contenção no PostgreSQL.

## 4.4 SAGA do fechamento de pedido

Reservar estoque, autorizar o pagamento e confirmar o pedido acontecem em serviços com bancos diferentes, então não existe uma transação única. A SAGA divide o fechamento em passos locais, cada um com uma compensação.

| Passo | Serviço | Compensação |
| --- | --- | --- |
| 1. Reservar estoque | Estoque | Liberar a reserva |
| 2. Autorizar pagamento | Pagamentos | Estornar a autorização (se o passo 3 falhar) |
| 3. Confirmar pedido e gravar `PedidoConfirmado` no outbox | Pedidos | Não tem: é o passo final |

**Orquestração ou coreografia:** a SAGA é **orquestrada** pelo serviço de Pedidos. Com só três passos e uma ordem fixa, a coreografia espalharia a lógica entre os serviços e dificultaria responder "onde este pedido parou?", que foi o incidente I6. O orquestrador grava cada passo, e o atendimento consulta esse histórico.

```mermaid
stateDiagram-v2
    accTitle: Estados do fechamento do pedido
    accDescr: A confirmação depende da reserva, da autorização e da gravação local. Falhas levam a cancelamento, estorno ou intervenção.
    [*] --> recebido
    recebido --> estoque_reservado: reserva ok
    recebido --> cancelado: sem estoque
    recebido --> requer_intervencao: reserva sem confirmação
    estoque_reservado --> autorizado: pagamento autorizado
    estoque_reservado --> requer_intervencao: resultado desconhecido
    autorizado --> confirmado: transação com outbox concluída
    autorizado --> estornando: gravação revertida
    estornando --> compensando: estorno concluído
    estornando --> requer_intervencao: estorno pendente
    estoque_reservado --> compensando: pagamento recusado ou indisponível
    compensando --> cancelado: estoque liberado
    compensando --> requer_intervencao: liberação falhou após 3 tentativas
    confirmado --> [*]
    cancelado --> [*]
    requer_intervencao --> cancelado: sem reserva e sem cobrança
    requer_intervencao --> compensando: reserva ativa sem cobrança ou com estorno
    requer_intervencao --> autorizado: autorização conciliada e reserva válida
```

*Figura 2 — Estados do pedido na SAGA de fechamento. Fonte: projeto Loja Aurora.*

**Leitura textual da figura:** o pedido começa em `recebido`. Se faltar saldo, o fluxo termina antes do pagamento. Se a reserva ficar sem resposta, o atendimento precisa verificar o estoque. Com a reserva confirmada, a SAGA solicita a autorização e só confirma a venda quando consegue gravar o pedido e o evento juntos. Uma recusa exige liberar o estoque. Se a gravação falhar após a autorização, o estorno deve ocorrer antes dessa liberação.

### Como interpretar as pendências no atendimento

A [SAGA da POC 2](../poc/2-fechamento-de-pedido/fechamento/saga.py) registra uma situação e um motivo. São dados internos do fechamento. O código HTTP da criação informa se a API registrou o pedido.

| Motivo registrado | Situação | O que verificar antes de prosseguir |
| --- | --- | --- |
| `RESERVA_INDETERMINADA` | `requer_intervencao` | A resposta do Estoque não chegou após as tentativas. Consultar a reserva pelo `pedido_id` antes de liberar o saldo. A SAGA ainda não chamou o pagamento. |
| `PAGAMENTO_INDETERMINADO` | `requer_intervencao` | O provedor pode ter autorizado a operação após o prazo. Manter a reserva e consultar o provedor com a mesma referência. Se a autorização e a reserva forem válidas, retomar a confirmação. |
| `ESTORNO_PENDENTE` | `requer_intervencao` | A gravação falhou depois da autorização e o estorno ficou sem confirmação. Manter a reserva até conciliar a operação com o provedor. |
| `CONFIRMACAO_FALHOU` | `cancelado` quando a compensação termina | A transação local foi revertida. A SAGA conseguiu estornar o pagamento e liberar o estoque. Conferir o histórico antes de orientar uma nova compra. |

Se a liberação da reserva também falhar, a SAGA acrescenta `COMPENSACAO_FALHOU` ao motivo inicial e mantém `requer_intervencao`. Por exemplo, `CONFIRMACAO_FALHOU; COMPENSACAO_FALHOU` indica que o estorno foi concluído e que a reserva ainda precisa de conferência.

A [POC 2](../poc/2-fechamento-de-pedido/evidencia.md) exercita a recusa, o timeout, a falha de gravação, o estorno e a falha de compensação. A consulta ao provedor e a retomada manual são passos propostos. Se o banco estiver inacessível, a recuperação precisa varrer pedidos não concluídos ao restabelecer a conexão.

**Proteção contra pedido duplicado (I2) em três pontos:** a `Idempotency-Key` na API (POC 1), o `pedido_id` como chave de idempotência na reserva de estoque e o `pedido_id` como chave de idempotência enviada ao provedor de pagamento (POC 2). Uma nova tentativa em qualquer ponto não gera um segundo efeito.

## 4.5 Prazo, nova tentativa e disjuntor

Toda chamada síncrona tem prazo. Sem prazo, uma dependência lenta prende as conexões de quem chama e a falha se espalha.

| Chamada | Prazo | Nova tentativa | Disjuntor | Se falhar |
| --- | --- | --- | --- | --- |
| Gateway → Pedidos | 2 s | O gateway não repete. O cliente mantém a chave ao repetir o POST | Não | `502` em falha de comunicação ou `504` se o prazo esgotar |
| Pedidos → Estoque (reservar) | 500 ms | 3 tentativas com intervalos de 50 e 100 ms | Sim | Sem saldo, cancelar. Sem resposta, conciliar a reserva |
| Pedidos → Pagamentos (autorizar) | 3 s (na POC, 0,5 s) | 3 tentativas com o mesmo `pedido_id` | Sim, abre com 5 falhas seguidas ou 50% em 20 chamadas | Recusa libera o estoque. Resultado incerto mantém a reserva |
| Pedidos → Estoque (liberar) | 500 ms | 3 vezes | Não | Pedido em `requer_intervencao` |
| Pós-venda → Transportadora (cotar) | 1,5 s | 2 vezes | Sim | Tabela de frete de contingência (C6) |
| Pós-venda → Emissor de NF-e | 5 s | Pela fila: até 3 recebimentos | Sim | Mensagem na DLQ e alarme |

**Como testar a contingência da transportadora.** Na homologação, simular 40 minutos de indisponibilidade e comparar o número de pedidos elegíveis com os aceitos. Conferir a cotação pela tabela local e, na recuperação, verificar se cada coleta pendente foi solicitada uma única vez. A indisponibilidade do provedor de pagamento na POC 2 é outro cenário.

**Orçamento de nova tentativa:** as tentativas só acontecem para erros transitórios (prazo esgotado, `503`). Um pagamento recusado não é repetido.

> Observação de projeto: com o prazo de 3 s do provedor e 3 tentativas, a autorização pode passar dos 2 s do gateway. Por isso o `POST /v1/pedidos` não espera a SAGA. Ele responde `201` assim que o pedido é registrado com a situação `recebido`, como a POC 1 faz, e a SAGA roda logo em seguida. O cliente acompanha a situação por `GET` ou recebe um *push* quando o pedido é confirmado ou cancelado.

## 4.6 CAP, CQRS e *event sourcing*

**CAP.** Numa falha de rede entre partes do sistema, é preciso escolher entre responder com dados possivelmente desatualizados (disponibilidade) ou recusar para não errar (consistência).

| Operação | Escolha | Por que |
| --- | --- | --- |
| Reserva de estoque no fechamento | Consistência | Vender o que não existe foi o incidente I3; melhor recusar a compra do que cancelar depois |
| Disponibilidade exibida na vitrine | Disponibilidade | A página de produto não pode cair; um atraso de até 5 s no saldo é aceito (C2), porque a reserva no fechamento é a verificação final |
| Consulta do pedido pelo cliente | Disponibilidade | Mostrar a última situação conhecida é melhor que um erro |

**CQRS.** A vitrine usa uma cópia de leitura do saldo, montada a partir do evento `EstoqueAlterado`, separada do modelo de escrita do Estoque. Isso tira a carga de leitura do catálogo (60 mil visualizações por minuto) de cima do banco que faz as reservas, que é a causa do I1. O custo é a consistência eventual: o item pode aparecer disponível por alguns segundos depois da última unidade ser reservada. O cliente só descobre no fechamento, e o C2 limita esse atraso a 5 s.

**Event sourcing: não adotado.** O pedido é guardado como estado atual, com o histórico de passos da SAGA numa tabela separada. Isso já responde "o que aconteceu com este pedido" (I6). *Event sourcing* traria versionamento de eventos, reconstrução de projeções e dificuldade para apagar dados pessoais (LGPD), sem um requisito que justifique.

## 4.7 Migração com estrangulador e chassi

A aplicação atual continua no ar durante a migração. O gateway é o ponto de estrangulamento: cada rota passa da aplicação antiga para o serviço novo quando o serviço está pronto.

| Fase | O que muda | Gatilho para avançar |
| --- | --- | --- |
| 0 | Gateway na frente da aplicação atual, com correlação e métricas. Nada muda para o cliente | Métricas de base coletadas por 2 semanas |
| 1 | Vitrine nova atende leitura de catálogo e busca (CQRS sobre os dados atuais) | p95 da página de produto abaixo de 300 ms com carga de teste |
| 2 | Estoque, Pagamentos e Pedidos novos atendem o fechamento; a aplicação antiga recebe `PedidoConfirmado` para seguir com o que ainda faz | Zero pedidos sem estoque em teste concorrente (C2) |
| 3 | Pós-venda assume entrega, fiscal e notificações | 2 semanas sem mensagem esquecida na DLQ |
| 4 | Clientes migra para um módulo restrito de Pedidos e as rotas restantes saem da aplicação antiga, que é desligada | Nenhuma rota restante no sistema antigo |

**Chassi.** Para não repetir em cada serviço o mesmo código transversal, todos usam uma biblioteca interna pequena (o chassi) com: log em JSON com `correlation_id`, propagação de *trace* (OpenTelemetry), leitura de configuração por variável de ambiente, rotas de saúde (`/health/live` e `/health/ready`), cliente HTTP com prazo e disjuntor e o formato Problem Details. O chassi tem versão e um dono (time Pedidos). Regra de negócio não entra no chassi.

## Referências

- [POC 2](../poc/2-fechamento-de-pedido/) e [`pedido-confirmado.yaml`](pedido-confirmado.yaml).
- Material da disciplina, Módulo 3: padrões e decisões, caso real Netflix.
- RICHARDSON, Chris. *Saga pattern*. microservices.io.
- FOWLER, Martin. *StranglerFigApplication*; *MonolithFirst*.

## Decisão registrada

[ADR-003 — Decomposição em serviços](../adr/ADR-003-decomposicao-em-servicos.md) · [Caso Netflix no material da disciplina](https://marco-mendes.github.io/arquitetura-software/modulo-3-servicos/casos-reais/)
