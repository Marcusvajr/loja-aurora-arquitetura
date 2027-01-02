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

O [ADR-001](../adr/ADR-001-estilo-inicial.md) propõe um monólito modular para a primeira etapa. Três fatores orientam a separação gradual dos serviços.

1. **Escala muito diferente.** Pela hipótese de C1, o catálogo receberia 60 mil visualizações por minuto, contra 120 pedidos por minuto (Parte 1, C1). Escalar tudo junto para atender o catálogo desperdiça recursos e mantém o risco de disputa do I1.
2. **Falha isolada.** O incidente I4 mostrou que um problema numa integração externa parou a compra. A Entrega e o Fiscal precisam poder ficar lentos ou fora do ar sem derrubar o fechamento.
3. **Consistência forte só onde precisa.** A reserva de estoque precisa de consistência forte (C2). A vitrine pode mostrar um saldo com alguns segundos de atraso.

A arquitetura de destino reúne os nove contextos em **cinco serviços de negócio** após a migração de Clientes. Ela está no [ADR-003](../adr/ADR-003-decomposicao-em-servicos.md), que substitui o ADR-001 na parte de implantação.

| Unidade | Contextos que reúne | Time dono | Por que fica separada |
| --- | --- | --- | --- |
| Vitrine | Catálogo, Carrinho, Importação | Vitrine | Escala de leitura muito maior que o resto (C1) |
| Pedidos | Pedidos e orquestrador da SAGA | Pedidos | Coração da venda; implanta sem depender dos outros times |
| Estoque | Estoque | Operações | Dono da consistência forte da reserva (C2) |
| Pagamentos | Pagamentos (adaptadores do provedor) | Pedidos | Isola a integração com dados financeiros e o disjuntor do provedor |
| Pós-venda | Entrega, Fiscal, Notificações | Operações | Reage a eventos e cota o frete; se parar, a Vitrine usa a cópia vigente para compras elegíveis (C6) |

O cadastro de Clientes fica no legado até a última fase. Depois, passa a ser um módulo de apoio em Pedidos, com tabelas e acesso próprios. Os cinco serviços representam a divisão de negócio. Gateway, BFFs e funções de apoio também têm implantação própria.

### Diagrama de contêineres

```mermaid
flowchart TB
    accTitle: Cinco serviços de negócio e seus dados
    accDescr: Os canais chegam aos serviços pelo gateway e pelos BFFs. Vitrine pede a cotação de frete ao Pós-venda. Pedidos confere preços e frete, reserva no Estoque e solicita autorização a Pagamentos. Cada serviço controla seus dados.
    canais["Canais de venda, atendimento e coletores"] --> gw["Gateway Kong"]
    gw -->|"site, atendimento e aplicativo"| bff["BFF Web e BFF Móvel"]
    gw -->|"marketplace"| ped
    gw -->|"marketplace"| vit
    gw -->|"movimentos do CD"| est
    bff --> vit["Vitrine"]
    bff --> ped["Pedidos · SAGA"]
    ped -->|"preço e frete"| vit
    ped -->|"reservar ou liberar"| est["Estoque"]
    ped -->|"autorizar ou estornar"| pag["Pagamentos"]
    vit -->|"cotar frete"| pos["Pós-venda"]
    pag --> prov["Provedor de pagamento"]
    pos --> ext["Transportadora e emissor fiscal"]
    vit --- dbv[("PostgreSQL, Redis<br/>e OpenSearch")]
    ped --- dbp[("PostgreSQL<br/>e outbox")]
    est --- dbe[("PostgreSQL<br/>e outbox")]
    pag --- dbpag[("PostgreSQL")]
    pos --- dbpos[("PostgreSQL, outbox<br/>e inbox")]
```

*Figura 1 — Contêineres do backend da Loja Aurora. Fonte: projeto Loja Aurora.*

**Leitura textual da figura:** o gateway encaminha os canais pelas rotas da [Parte 5](5-governanca.md). Cada serviço acessa apenas seus próprios dados. As setas mostram chamadas diretas, e as linhas sem ponta ligam cada serviço ao seu banco. Os dois BFFs aparecem juntos porque chamam os mesmos serviços. Pedidos confere preço e frete na Vitrine, solicita reserva em Estoque e delega a autorização a Pagamentos. A Vitrine pede a cotação de frete ao Pós-venda.

```mermaid
flowchart LR
    accTitle: Eventos entre os serviços de negócio
    accDescr: Pedidos, Estoque e Pós-venda publicam eventos no SNS e SQS. Vitrine, Pós-venda e Pedidos consomem os eventos de interesse.
    p1["Pedidos"] -.->|"confirmação ou cancelamento"| broker[["SNS e SQS"]]
    p2["Estoque"] -.->|"saldo por SKU"| broker
    p3["Pós-venda"] -.->|"nota, despacho e entrega"| broker
    broker -.->|"eventos de pedido"| c1["Pós-venda"]
    broker -.->|"saldo por SKU"| c2["Vitrine"]
    broker -.->|"despacho e entrega"| c3["Pedidos"]
```

*Figura 2 — Eventos entre os serviços de negócio. Fonte: projeto Loja Aurora.*

**Leitura textual da figura:** à esquerda estão os serviços que publicam e à direita os que consomem. Pedidos e Pós-venda aparecem dos dois lados. A Vitrine recebe alterações de saldo. O Pós-venda recebe confirmações e cancelamentos, trata nota e entrega e comunica o andamento a Pedidos. A [Parte 6](6-eventos.md) detalha os consumidores.

## 4.3 Dono de cada dado e persistência

| Dado | Dono | Banco | Quem mais usa e como |
| --- | --- | --- | --- |
| Produto, preço de vitrine, fotos | Vitrine | PostgreSQL (fonte) + OpenSearch (busca) | Pedidos recebe o preço no corpo do pedido e confere com a Vitrine por API |
| Carrinho e cotação de frete escolhida | Vitrine | Redis por 7 dias para o carrinho. A cotação tem validade própria | Pedidos confere preço e frete com a Vitrine por API |
| Tabela de frete de contingência | Pós-venda (Entrega) | PostgreSQL | Vitrine mantém uma cópia, atualizada por API uma vez por dia |
| Pedido, itens, frete confirmado, valor a pagar, situação, passos da SAGA, outbox | Pedidos | PostgreSQL | Pós-venda recebe por evento; atendimento consulta por API |
| Chaves de idempotência | Pedidos | PostgreSQL, guardadas por 24 h | Ninguém |
| Saldo e reservas por SKU, outbox | Estoque | PostgreSQL | Vitrine mantém uma cópia de leitura atualizada por evento (CQRS) |
| Referência da transação e resultado da autorização | Pagamentos | PostgreSQL | Pedidos recebe o código na resposta |
| Notas fiscais, entregas, notificações enviadas, *inbox*, outbox | Pós-venda | PostgreSQL | Atendimento consulta por API |
| Cadastro do cliente (nome, CPF, e-mail, telefone e endereço completo) | Clientes em Pedidos após a migração | PostgreSQL com criptografia em repouso | Fiscal, Entrega e Notificações consultam por API apenas os campos autorizados para cada função. O evento [PedidoConfirmado](pedido-confirmado.yaml) inclui o identificador do cliente e, do endereço de entrega, apenas CEP, cidade e UF |

**Regra:** nenhum serviço lê o banco de outro. Cada serviço tem usuário de banco próprio, com acesso só ao seu esquema. A persistência poliglota fica restrita a onde a forma de acesso pede: OpenSearch para busca textual e Redis para carrinho e cache. Os demais dados usam PostgreSQL para reduzir a variedade de bancos que os três times precisam administrar.

**Última unidade.** Em produção, Estoque executa `UPDATE saldos SET disponivel = disponivel - :q WHERE sku = :sku AND disponivel >= :q` para cada item, em ordem de SKU, na mesma transação que registra a reserva única por pedido e o evento de saldo no outbox. Se qualquer atualização afetar zero linhas, desfaz a transação inteira. O teste local usa uma trava em memória e não mede contenção no PostgreSQL.

## 4.4 SAGA do fechamento de pedido

Reservar estoque, autorizar o pagamento e confirmar o pedido acontecem em serviços com bancos diferentes, então não existe uma transação única. A SAGA divide o fechamento em passos locais, cada um com uma compensação.

| Passo | Serviço | Compensação |
| --- | --- | --- |
| 1. Reservar estoque | Estoque | Liberar a reserva |
| 2. Autorizar pagamento | Pagamentos | Estornar a autorização (se o passo 3 falhar) |
| 3. Confirmar pedido e gravar `PedidoConfirmado` no outbox | Pedidos | Não tem: é o passo final |

**Conferência antes do passo 1.** Pedidos consulta a Vitrine para conferir o preço dos itens e a [cotação escolhida no carrinho](3-apis-e-integracoes.md). A conferência usa os dados já registrados, sem nova chamada à transportadora. Pedidos verifica se a cotação está válida para a conta, os itens, as quantidades e o destino. Com os valores confirmados, registra o frete e o total a pagar. O passo 2 autoriza exatamente esse total.

Se a cotação vencer, os valores divergirem ou a Vitrine não responder após as tentativas, o pedido termina em `cancelado`, sem reserva nem cobrança. O cliente volta ao carrinho para confirmar uma nova compra. A repetição da solicitação original com a mesma chave recupera o resultado anterior. A POC 2 começa na reserva e não executa essa conferência.

**Orquestração ou coreografia:** a SAGA é **orquestrada** pelo serviço de Pedidos. Com só três passos e uma ordem fixa, a coreografia espalharia a lógica entre os serviços e dificultaria responder "onde este pedido parou?", que foi o incidente I6. O orquestrador grava cada passo, e o atendimento consulta esse histórico.

```mermaid
stateDiagram-v2
    accTitle: Estados do fechamento do pedido
    accDescr: A confirmação depende da conferência de preço, da reserva, da autorização e da gravação local. Falhas levam a cancelamento, estorno ou intervenção.
    [*] --> recebido
    recebido --> estoque_reservado: reserva ok
    recebido --> cancelado: falha na conferência ou sem estoque
    recebido --> requer_intervencao: reserva sem confirmação
    estoque_reservado --> autorizado: pagamento autorizado
    estoque_reservado --> requer_intervencao: pagamento sem confirmação
    autorizado --> confirmado: transação com outbox concluída
    autorizado --> estornando: gravação revertida
    estornando --> compensando: estorno concluído
    estornando --> requer_intervencao: estorno pendente
    estoque_reservado --> compensando: recusa definitiva ou falha sem autorização
    compensando --> cancelado: estoque liberado
    compensando --> requer_intervencao: liberação falhou após 3 tentativas
    confirmado --> [*]
    cancelado --> [*]
    requer_intervencao --> cancelado: sem reserva e sem cobrança
    requer_intervencao --> compensando: reserva ativa sem cobrança ou com estorno
    requer_intervencao --> autorizado: autorização conciliada e reserva válida
```

*Figura 3 — Estados do pedido na SAGA de fechamento. Fonte: projeto Loja Aurora.*

**Leitura textual da figura:** o pedido começa em `recebido`. Se a conferência de preço e frete falhar ou faltar saldo, o fluxo termina antes do pagamento. Se a reserva ficar sem resposta, o atendimento precisa verificar o estoque. Com a reserva confirmada, a SAGA solicita a autorização e só confirma a venda quando consegue gravar o pedido e o evento juntos. Uma recusa definitiva permite liberar o estoque. Se uma tentativa anterior ficou sem resposta, uma recusa posterior pode deixar a primeira autorização em aberto. Se a gravação falhar após a autorização, o estorno deve ocorrer antes dessa liberação. Uma reserva ou autorização incerta, um estorno pendente ou uma falha ao devolver o saldo levam a `requer_intervencao`. As saídas desse estado representam a conciliação proposta para a operação. A POC 2 registra a pendência e encerra a execução nesse ponto.

### Como interpretar as pendências no atendimento

A [SAGA da POC 2](../poc/2-fechamento-de-pedido/fechamento/saga.py) registra uma situação e um motivo. São dados internos do fechamento. O código HTTP da criação informa se a API registrou o pedido.

| Motivo registrado | Situação | O que verificar antes de prosseguir |
| --- | --- | --- |
| `PRECO_DIVERGENTE` ou `PRECO_NAO_CONFIRMADO` (proposta, fora da POC 2) | `cancelado` | Não há reserva nem cobrança. Orientar o cliente a atualizar o carrinho e comprar de novo com outra chave. |
| `RESERVA_INDETERMINADA` | `requer_intervencao` | A resposta do Estoque não chegou após as tentativas. Consultar a reserva pelo `pedido_id` antes de liberar o saldo. A SAGA ainda não chamou o pagamento. |
| `PAGAMENTO_INDETERMINADO` | `requer_intervencao` | A autorização pode ter ocorrido mesmo sem resposta. Uma recusa na segunda tentativa não descarta a primeira autorização. Manter a reserva e consultar o provedor pelo `pedido_id`. Se a autorização e a reserva forem válidas, retomar a confirmação. |
| `ESTORNO_PENDENTE` | `requer_intervencao` | A gravação falhou depois da autorização e o estorno ficou sem confirmação. Manter a reserva até conciliar a operação com o provedor. |
| `CONFIRMACAO_FALHOU` | `cancelado` quando a compensação termina | A transação local foi revertida. A SAGA conseguiu estornar o pagamento e liberar o estoque. Conferir o histórico antes de orientar uma nova compra. |

Se a liberação da reserva também falhar, a SAGA acrescenta `COMPENSACAO_FALHOU` ao motivo inicial e mantém `requer_intervencao`. Por exemplo, `CONFIRMACAO_FALHOU; COMPENSACAO_FALHOU` indica que o estorno foi concluído e que a reserva ainda precisa de conferência.

A [POC 2](../poc/2-fechamento-de-pedido/evidencia.md) exercita a perda da resposta do Estoque, a recusa definitiva, o prazo esgotado no pagamento, a recusa após uma autorização sem resposta, a falha de gravação, o estorno e a falha de compensação. A consulta ao provedor e a retomada manual são passos propostos. Se o banco estiver inacessível, a recuperação precisa varrer pedidos não concluídos ao restabelecer a conexão.

**Proteção contra pedido duplicado (I2) em três pontos:** a `Idempotency-Key` na API (POC 1), o `pedido_id` como chave de idempotência na reserva de estoque e o `pedido_id` como chave de idempotência enviada ao provedor de pagamento (POC 2). Uma nova tentativa em qualquer ponto não gera um segundo efeito.

## 4.5 Prazo, nova tentativa e disjuntor

Toda chamada síncrona tem prazo. Sem prazo, uma dependência lenta prende as conexões de quem chama e a falha se espalha.

| Chamada | Prazo | Nova tentativa | Disjuntor | Se falhar |
| --- | --- | --- | --- | --- |
| Gateway → Pedidos | 2 s | O gateway não repete. O cliente mantém a chave ao repetir o POST | Não | `502` em falha de comunicação ou `504` se o prazo esgotar |
| Pedidos → Vitrine (conferir preço e frete) | 500 ms | 3 tentativas com intervalos de 50 e 100 ms | Sim | Cancelar antes da reserva |
| Pedidos → Estoque (reservar) | 500 ms | 3 tentativas com intervalos de 50 e 100 ms | Sim | Sem saldo, cancelar. Sem resposta, conciliar a reserva |
| Pedidos → Pagamentos (autorizar) | 3 s (na POC, 0,5 s) | 3 tentativas com o mesmo `pedido_id` | Sim, abre com 5 falhas seguidas ou 50% em 20 chamadas | Recusa definitiva libera o estoque. Resultado incerto mantém a reserva |
| Pedidos → Estoque (liberar) | 500 ms | 3 vezes | Não | Pedido em `requer_intervencao` |
| Vitrine → Pós-venda (cotar frete) | 3,5 s | Não repete, porque o Pós-venda já repete | Sim | Usar a cópia vigente se houver cobertura. Caso contrário, bloquear a compra sem cotação válida (C6) |
| Pós-venda → Transportadora (cotar) | 1,5 s | 2 tentativas no total | Sim | Usar a tabela vigente para compras elegíveis (C6) |
| Pós-venda → Emissor de NF-e | 5 s | Pela fila: até 3 recebimentos | Sim | Mensagem na DLQ e alarme |

**Como testar a contingência em homologação.** O prazo de 3,5 s da Vitrine é uma hipótese para acomodar duas tentativas de 1,5 s e a comunicação entre os serviços. A cotação ocorre no carrinho, fora do prazo do POST de criação do pedido.

1. Simular 40 minutos com a transportadora fora do ar. Conferir a tarifa aplicada e comparar os pedidos elegíveis com os aceitos. Repetir com o Pós-venda parado. Na recuperação, verificar se cada coleta pendente foi solicitada uma única vez.
2. Sem resposta do Pós-venda e sem cotação anterior válida, testar a cópia ausente, vencida e sem cobertura. Verificar que os itens continuam no carrinho e que não houve reserva nem autorização de pagamento.
3. Deixar a cotação vencer entre o carrinho e o POST. Conferir o cancelamento antes da reserva. Em uma nova compra com cotação válida, repetir o POST com a mesma chave e verificar uma única autorização pela soma dos itens e do frete.

Esses ensaios são propostos. A POC 2 simula a indisponibilidade do provedor de pagamento, que é outro cenário.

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
