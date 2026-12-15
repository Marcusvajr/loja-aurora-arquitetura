# Parte 4 · Serviços e dados

Esta parte define os *bounded contexts*, decide quais partes viram serviços separados, diz quem é dono de cada dado, desenha a SAGA do fechamento de pedido e as proteções contra falha parcial, e explica a migração a partir da aplicação atual. Os cenários guias são C1 (pico), C2 (estoque), C5 (efeito único) e C6 (falha externa).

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

O [ADR-001](../adr/ADR-001-estilo-inicial.md) começou com um monólito modular e definiu quando revisar. A análise das forças mostra três motivos medidos ou observados para separar algumas partes, e nenhum motivo para separar todas:

1. **Escala muito diferente.** No pico, o catálogo recebe cerca de 60 mil visualizações por minuto, contra 120 pedidos por minuto (Parte 1, C1). Escalar tudo junto para atender o catálogo desperdiça recursos e mantém o risco de disputa do I1.
2. **Falha isolada.** O incidente I4 mostrou que um problema numa integração externa parou a compra. A Entrega e o Fiscal precisam poder ficar lentos ou fora do ar sem derrubar o fechamento.
3. **Consistência forte só onde precisa.** A reserva de estoque precisa de consistência forte (C2). A vitrine pode mostrar um saldo com alguns segundos de atraso.

A decisão é ter **cinco unidades de implantação**, mais próximas de macrosserviços do que de microsserviços. Ela está no [ADR-003](../adr/ADR-003-decomposicao-em-servicos.md), que substitui o ADR-001 na parte de implantação.

| Unidade | Contextos que reúne | Time dono | Por que fica separada |
| --- | --- | --- | --- |
| Vitrine | Catálogo, Carrinho, Importação | Vitrine | Escala de leitura muito maior que o resto (C1) |
| Pedidos | Pedidos e orquestrador da SAGA | Pedidos | Coração da venda; implanta sem depender dos outros times |
| Estoque | Estoque | Operações | Dono da consistência forte da reserva (C2) |
| Pagamentos | Pagamentos (adaptadores do provedor) | Pedidos | Isola a integração com dados financeiros e o disjuntor do provedor |
| Pós-venda | Entrega, Fiscal, Notificações | Operações | Reage a eventos; pode atrasar sem parar a venda (C6) |

Clientes continua como módulo do sistema atual na primeira fase e é tratado na migração (seção 4.7).

### Diagrama de contêineres

```mermaid
flowchart TB
    canais["Site · Aplicativo · Marketplace · Coletores"] --> cdn["CDN"]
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
        vit["Vitrine<br/>(catálogo, carrinho, importação)"]
        ped["Pedidos<br/>(API + orquestrador SAGA)"]
        est["Estoque"]
        pag["Pagamentos"]
        pos["Pós-venda<br/>(entrega, fiscal, notificações)"]
        topico[["Tópicos de eventos<br/>(SNS + SQS)"]]
        dbv[("OpenSearch + PostgreSQL<br/>+ Redis")]
        dbp[("PostgreSQL Pedidos<br/>+ outbox")]
        dbe[("PostgreSQL Estoque")]
        dbpos[("PostgreSQL Pós-venda")]
    end

    ped -->|"HTTP: reservar / liberar"| est
    ped -->|"HTTP: autorizar / estornar"| pag
    ped -->|"PedidoConfirmado"| topico
    est -->|"EstoqueAlterado"| topico
    topico --> pos
    topico --> vit
    vit --- dbv
    ped --- dbp
    est --- dbe
    pos --- dbpos
    pag --> provedor["Provedor de pagamento"]
    pos --> transp["Transportadora"]
    pos --> nfe["Emissor de NF-e"]
```

**Texto alternativo:** diagrama de contêineres. Os canais passam pela CDN e pelo gateway, que encaminha para os BFFs Web e Móvel ou direto para Vitrine e Pedidos. Pedidos chama Estoque e Pagamentos por HTTP e publica PedidoConfirmado no tópico de eventos. Estoque publica EstoqueAlterado. Pós-venda e Vitrine consomem os eventos. Cada serviço tem o próprio banco. Pagamentos fala com o provedor e Pós-venda com a transportadora e o emissor de NF-e.

*Figura 1 — Contêineres do backend da Loja Aurora. Fonte: autor.*

**Leitura textual da figura:** os quatro canais chegam pela CDN, que guarda em cache as páginas do catálogo, e depois pelo gateway. O gateway manda o site para o BFF Web, o aplicativo para o BFF Móvel, e o marketplace e os coletores direto para Vitrine e Pedidos. Pedidos é o único serviço que faz chamadas síncronas a outros: pede reserva e liberação ao Estoque e autorização e estorno a Pagamentos. Quando o pedido é confirmado, Pedidos publica o evento no tópico. O Estoque publica um evento quando o saldo muda. O Pós-venda consome os eventos de pedido, e a Vitrine consome os de estoque para atualizar a disponibilidade exibida. Cada serviço tem o próprio banco. Só Pagamentos e Pós-venda falam com sistemas externos.

## 4.3 Dono de cada dado e persistência

| Dado | Dono | Banco | Quem mais usa e como |
| --- | --- | --- | --- |
| Produto, preço de vitrine, fotos | Vitrine | PostgreSQL (fonte) + OpenSearch (busca) | Pedidos recebe o preço no corpo do pedido e confere com a Vitrine por API |
| Carrinho | Vitrine | Redis com expiração de 7 dias | Ninguém |
| Pedido, itens, situação, passos da SAGA, outbox | Pedidos | PostgreSQL | Pós-venda recebe por evento; atendimento consulta por API |
| Chaves de idempotência | Pedidos | PostgreSQL, guardadas por 24 h | Ninguém |
| Saldo e reservas por SKU | Estoque | PostgreSQL | Vitrine mantém uma cópia de leitura atualizada por evento (CQRS) |
| Autorização de pagamento (token e código, nunca o cartão) | Pagamentos | PostgreSQL | Pedidos recebe o código na resposta |
| Notas fiscais, entregas, notificações enviadas, *inbox* | Pós-venda | PostgreSQL | Atendimento consulta por API |
| Dados pessoais (nome, CPF, e-mail, endereço) | Clientes | PostgreSQL com criptografia em repouso | Fiscal e Notificações consultam por API com escopo próprio; os eventos não carregam esses dados (LGPD) |

**Regra:** nenhum serviço lê o banco de outro. Cada serviço tem usuário de banco próprio, com acesso só ao seu esquema. A persistência poliglota fica restrita a onde a forma de acesso pede: OpenSearch para busca textual e Redis para carrinho e cache. O resto usa PostgreSQL, que a equipe já conhece.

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
    [*] --> recebido
    recebido --> estoque_reservado: reserva ok
    recebido --> cancelado: sem estoque
    estoque_reservado --> confirmado: pagamento autorizado
    estoque_reservado --> compensando: pagamento recusado ou indisponível
    compensando --> cancelado: estoque liberado
    compensando --> requer_intervencao: liberação falhou após 3 tentativas
    confirmado --> [*]
    cancelado --> [*]
    requer_intervencao --> cancelado: atendimento resolve
```

**Texto alternativo:** máquina de estados do pedido. De recebido, o pedido vai para estoque reservado ou para cancelado se não houver estoque. De estoque reservado, vai para confirmado se o pagamento for autorizado, ou para compensando se o pagamento for recusado ou estiver indisponível. De compensando, vai para cancelado quando o estoque é liberado, ou para requer intervenção se a liberação falhar três vezes. O atendimento pode levar um pedido de requer intervenção para cancelado.

*Figura 2 — Estados do pedido na SAGA de fechamento. Fonte: autor.*

**Leitura textual da figura:** todo pedido começa como recebido. Se o estoque não tem os itens, o pedido é cancelado na hora, sem chamar o pagamento. Com a reserva feita, o pagamento é pedido. Autorizado, o pedido é confirmado. Recusado ou indisponível, a SAGA compensa liberando o estoque e o pedido termina cancelado. Se nem a liberação funciona depois de três tentativas, o pedido vai para requer intervenção, que é uma fila do atendimento, em vez de fingir que foi cancelado.

A [POC 2](../poc/2-fechamento-de-pedido/) implementa essa SAGA e mostra cada caminho na [evidência](../poc/2-fechamento-de-pedido/evidencia.md).

**Proteção contra pedido duplicado (I2) em três pontos:** a `Idempotency-Key` na API (POC 1), o `pedido_id` como chave de idempotência na reserva de estoque e o `pedido_id` como chave de idempotência enviada ao provedor de pagamento (POC 2). Uma nova tentativa em qualquer ponto não gera um segundo efeito.

## 4.5 Prazo, nova tentativa e disjuntor

Toda chamada síncrona tem prazo. Sem prazo, uma dependência lenta prende as conexões de quem chama e a falha se espalha.

| Chamada | Prazo | Nova tentativa | Disjuntor | Se falhar |
| --- | --- | --- | --- | --- |
| Gateway → Pedidos | 2 s | Não (o cliente repete com a mesma chave) | Não | `504` para o cliente |
| Pedidos → Estoque (reservar) | 500 ms | 3 vezes, espera de 50, 100 ms | Sim | Pedido cancelado, cliente tenta de novo |
| Pedidos → Pagamentos (autorizar) | 3 s (na POC, 0,5 s) | 3 vezes com o mesmo `pedido_id` | Sim, abre com 5 falhas seguidas ou 50% em 20 chamadas | Compensação: libera estoque |
| Pedidos → Estoque (liberar) | 500 ms | 3 vezes | Não | Pedido em `requer_intervencao` |
| Pós-venda → Transportadora (cotar) | 1,5 s | 2 vezes | Sim | Tabela de frete de contingência (C6) |
| Pós-venda → Emissor de NF-e | 5 s | Pela fila: até 3 recebimentos | Sim | Mensagem na DLQ e alarme |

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
| 2 | Estoque e Pedidos novos atendem o fechamento; a aplicação antiga recebe `PedidoConfirmado` para seguir com o que ainda faz | Zero pedidos sem estoque em teste concorrente (C2) |
| 3 | Pós-venda assume entrega, fiscal e notificações | 2 semanas sem mensagem esquecida na DLQ |
| 4 | Clientes e o restante saem da aplicação antiga, que é desligada | Nenhuma rota restante no sistema antigo |

**Chassi.** Para não repetir em cada serviço o mesmo código transversal, todos usam uma biblioteca interna pequena (o chassi) com: log em JSON com `correlation_id`, propagação de *trace* (OpenTelemetry), leitura de configuração por variável de ambiente, rotas de saúde (`/health/live` e `/health/ready`), cliente HTTP com prazo e disjuntor e o formato Problem Details. O chassi tem versão e um dono (time Pedidos). Regra de negócio não entra no chassi.

## Referências

- [POC 2](../poc/2-fechamento-de-pedido/) e [`pedido-confirmado.yaml`](pedido-confirmado.yaml).
- Material da disciplina, Módulo 3: padrões e decisões, caso real Netflix.
- RICHARDSON, Chris. *Saga pattern*. microservices.io.
- FOWLER, Martin. *StranglerFigApplication*; *MonolithFirst*.
