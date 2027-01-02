# Parte 3 · APIs e integrações

## 3.1 Tipos de API por consumidor

| Consumidor | Tipo de API | Estilo | Por que |
| --- | --- | --- | --- |
| Site | Web, por um *backend for frontend* (BFF Web) | REST/JSON | Páginas de produto cacheáveis em CDN; o BFF junta catálogo, preço e disponibilidade em uma chamada |
| Aplicativo | Móvel, por um BFF Móvel | REST/JSON | Versões antigas continuam instaladas (I5); o BFF traduz o contrato interno para cada versão do app |
| Marketplace parceiro | Integração com parceiro, pela API pública | REST/JSON com OpenAPI | Consumidor que a loja não controla: precisa de contrato publicado, chave, cota e *sandbox* |
| Coletores do centro de distribuição | Dispositivo (IoT de borda) | REST/JSON com operações idempotentes e envio em lote | Se o Wi-Fi do CD cair, o coletor guarda as leituras e reenvia o lote com a mesma chave |
| Atendimento | Web interna, pelo BFF Web com escopo de atendimento | REST/JSON | Consulta de pedido e da trilha de passos da SAGA (I6) |
| Provedor de pagamento e transportadora (de volta para a loja) | Integração por *webhook* | REST/JSON recebido, com assinatura HMAC | Avisos assíncronos (captura confirmada, objeto entregue) |
| Serviços internos entre si | Interna | REST/JSON e eventos | Pedidos consulta a Vitrine, reserva em Estoque e solicita autorização a Pagamentos. A Vitrine pede a cotação de frete ao Pós-venda, que depois da confirmação acompanha o pedido por eventos (Parte 6) |

O site, o app e o parceiro compartilham o mesmo recurso de pedido. Essa é a API multicanal. A integração em nuvem ocorre por APIs do S3, SNS e SQS, acessadas com uma identidade de serviço. Não se entrega uma credencial de nuvem ao navegador.

Todos os canais externos passam pelo gateway (Parte 5). Os BFFs ficam atrás do gateway e não têm regra de negócio: só agregam e adaptam.

## 3.2 Estilo de interação

| Critério | REST | gRPC | GraphQL | WebSocket |
| --- | --- | --- | --- | --- |
| Consumidor externo que a loja não controla | Bom: HTTP comum, OpenAPI, ferramentas em toda linguagem | Ruim: exige HTTP/2 e código gerado no parceiro | Médio: flexível, mas o parceiro precisa aprender o esquema | Ruim: conexão persistente para um fluxo de requisição e resposta |
| Cache na CDN (C1) | Bom: GET com `Cache-Control` e `ETag` | Ruim | Ruim: quase tudo é POST | Não se aplica |
| Efeito único (C5) | Bom: `Idempotency-Key` em cabeçalho, prática conhecida | Possível, com metadado | Possível, por mutação | Difícil |
| Evolução sem quebrar (C3) | Bom com regras aditivas e verificação de contrato | Bom: Protobuf tolera campo novo | Bom: campos novos não quebram consultas antigas | Depende do formato da mensagem |
| Custo para a equipe | Baixo pela disponibilidade de bibliotecas HTTP | Médio | Médio a alto: resolvedores, limite de complexidade de consulta | Médio |

**Escolha:** REST com contrato OpenAPI para todas as APIs externas e internas. gRPC, GraphQL e WebSocket ficam fora por enquanto. O acompanhamento do pedido no aplicativo usa notificação *push* mais consulta com `ETag`, em vez de conexão aberta. A decisão está no [ADR-002](../adr/ADR-002-estilo-de-api.md).

A API usa recursos identificados por URI, métodos HTTP e representações JSON. Cada chamada leva a autenticação necessária, sem sessão no servidor. O GET é seguro e idempotente. O POST precisa da chave para repetir uma criação com segurança. A CDN pode armazenar páginas públicas, mas respostas com pedidos de clientes devem usar `Cache-Control: private, no-store`. A criação indica a URI de consulta em `Location`. A POC cobre esse vínculo e não implementa navegação completa por hipermídia.

## 3.3 Contrato da API de Pedidos

O contrato está em [`openapi.yaml`](openapi.yaml) (OpenAPI 3.1) e foi escrito antes do código. A [POC 1](../poc/1-api-de-pedidos/) o implementa e valida cada resposta contra ele nos testes.

| Operação | O que faz | Respostas |
| --- | --- | --- |
| `POST /v1/pedidos` | Cria um pedido. Exige `Idempotency-Key`. | `201` criado, `200` repetição da mesma chave, `400`, `401`, `403`, `409`, `422`, `429`, `502`, `503`, `504` |
| `GET /v1/pedidos/{pedido_id}` | Consulta um pedido | `200`, `400`, `401`, `403`, `404`, `429`, `502`, `504` |

Decisões do contrato:

- **`Idempotency-Key` obrigatória no POST.** O aplicativo e o site geram um UUID quando o cliente abre a tela de confirmação e reenviam o mesmo valor em qualquer nova tentativa. Na mesma conta, a mesma chave com o mesmo corpo devolve o pedido original com `200` e o cabeçalho `Idempotent-Replayed: true`. Isso resolve o incidente I2 na borda. A POC mostra 10 cliques simultâneos gerando 1 pedido.
- **Dinheiro como texto** (`"349.90"`), para evitar erro de arredondamento de ponto flutuante entre linguagens.
- **`situacao` com valores extensíveis.** O contrato avisa que valores novos podem aparecer e que o consumidor deve tratar valor desconhecido como "em processamento".
- **Erros no formato Problem Details (RFC 9457)**, com um campo `codigo` estável para o consumidor tratar e o `correlation_id` para o atendimento rastrear (I6).

## 3.4 Mapa de erros

| HTTP | `codigo` | Quem gera | Quando | O que o consumidor faz |
| --- | --- | --- | --- | --- |
| 400 | `IDEMPOTENCY_KEY_AUSENTE` | API | POST sem `Idempotency-Key` | Corrigir o cliente; não repetir |
| 400 | `IDEMPOTENCY_KEY_INVALIDA`, `PEDIDO_ID_INVALIDO` | API | Chave fora de 8 a 64 caracteres ou identificador malformado | Corrigir o formato |
| 401 | `TOKEN_AUSENTE`, `TOKEN_INVALIDO` | Gateway | Sem token, token expirado ou assinatura inválida | Renovar o token e repetir |
| 403 | `ESCOPO_INSUFICIENTE` | Gateway | Token sem o escopo da operação | Não repetir; pedir o escopo |
| 403 | `PEDIDO_DE_OUTRO_CLIENTE` | API | Cliente tentando criar ou consultar pedido em nome de outra conta | Não repetir |
| 404 | `ROTA_NAO_PUBLICADA` | Gateway | Método ou caminho sem regra de encaminhamento na POC | Conferir o método e a URL antes de repetir |
| 404 | `PEDIDO_NAO_ENCONTRADO` | API | Pedido inexistente | Não repetir |
| 409 | `IDEMPOTENCY_KEY_REUTILIZADA` | API | Mesma chave com corpo diferente | Gerar nova chave só se for uma nova compra |
| 422 | `CORPO_INVALIDO` | API | Corpo fora do esquema | Corrigir o corpo |
| 422 | `PEDIDO_SEM_ITENS`, `PEDIDO_COM_ITENS_DEMAIS`, `QUANTIDADE_INVALIDA`, `SKU_REPETIDO`, `PRECO_INVALIDO` | API (domínio) | Regra de pedido violada | Mostrar a mensagem ao cliente |
| 429 | `LIMITE_EXCEDIDO` | Gateway | Cota do consumidor estourada | Esperar o tempo de `Retry-After` |
| 502 | `FALHA_COMUNICACAO_PEDIDOS` | Gateway | Falha de comunicação com a API, como conexão recusada | Aguardar antes de tentar novamente. Manter a mesma chave e o mesmo corpo no POST |
| 503 | `SERVICO_INDISPONIVEL` | Gateway ou API | Dependência obrigatória fora do ar | Usar espera exponencial e manter a mesma chave e o mesmo corpo. Se o Redis cair, aguardar a [liberação de novos pedidos](7-nuvem-e-implantacao.md) antes de reenviar |
| 504 | `UPSTREAM_INDISPONIVEL` | Gateway | O gateway não obteve resposta da API no prazo de 2 s | No POST, reenviar o mesmo corpo com a mesma chave. No GET, consultar o mesmo pedido |

A POC 1 usa o identificador autenticado para verificar a titularidade. Simula o valor do item informado no corpo. Em produção, antes da reserva, Pedidos confere preço e frete com a Vitrine e cancela o pedido se houver divergência ([Parte 4](4-servicos-e-dados.md)). O `503` está previsto para a indisponibilidade de uma dependência obrigatória e não é simulado nesta API.

Regra geral: erros `4xx` não são repetidos, exceto `401` (depois de renovar o token) e `429` (depois do `Retry-After`). O gateway faz uma única tentativa por requisição. Se o cliente receber `502` ou `504`, a falha pode ter ocorrido depois da gravação. A consulta por GET não exige chave de idempotência.

Por exemplo, a API grava o pedido, mas o gateway recebe um erro de tempo esgotado ao ler a resposta. O aplicativo recebe `504` e reenvia o POST com a mesma conta, chave e corpo. A API recupera o pedido original e retorna `200` com `Idempotent-Replayed: true`. Gerar uma chave nova nessa situação pode duplicar a compra.

## 3.5 Evolução do contrato

O incidente I5 aconteceu porque um campo foi renomeado e a versão antiga do aplicativo parou de exibir pedidos. As regras abaixo atendem o cenário C3.

| Regra | Como é garantida |
| --- | --- |
| Dentro de `/v1`, só mudanças aditivas: campo novo opcional, valor novo de enumeração, operação nova | Comparação automática do `openapi.yaml` novo com o publicado (oasdiff) na esteira; mudança incompatível reprova o *build* |
| Nenhum campo é removido ou renomeado em `/v1` | Mesma verificação e teste de contrato na POC 1 (`test_validador_de_contrato_detecta_campo_renomeado`) |
| Consumidores ignoram campos desconhecidos (leitor tolerante) | Diretriz do portal do desenvolvedor e geração de cliente com `additionalProperties` liberado |
| Mudança incompatível vira `/v2`, publicada em paralelo | Gateway roteia `/v1` e `/v2` para versões diferentes |
| A versão antiga recebe os cabeçalhos `Deprecation` e `Sunset` e é mantida por no mínimo 6 meses e até o uso ficar abaixo de 2% das chamadas | Métrica de chamadas por versão e por consumidor no gateway |
| O BFF Móvel absorve diferenças entre versões do aplicativo | O aplicativo envia `X-App-Version`; o BFF adapta a resposta |

## 3.6 Adaptadores de pagamento e transportadora

Os módulos de Pagamentos e de Entrega seguem portas e adaptadores com um núcleo estável e um plugin por provedor (microkernel, Parte 2). O núcleo define o contrato. Cada plugin traduz o contrato para a API do provedor e funciona como camada anticorrupção: o modelo do provedor não vaza para o resto do backend.

```mermaid
flowchart TB
    accTitle: Adaptadores de pagamento e frete
    accDescr: Pedidos delega a autorização e o estorno a Pagamentos. A Vitrine pede a cotação de frete a Entrega. A tabela de contingência atende só a cotação, em Entrega ou na cópia da Vitrine.
    ped["Pedidos · SAGA"] -->|"autorizar ou estornar"| pag["Pagamentos"]
    pag --> portaP["Porta ProvedorPagamento"]
    portaP --> pA["Adaptador do provedor A"]
    portaP -.-> pB["Provedor B · futuro"]
    pA --> extP["API de pagamento"]
    vit["Vitrine · Carrinho"] -->|"cotar frete"| ent["Entrega · Pós-venda"]
    vit -.->|"Pós-venda sem resposta"| tV["Cópia da tabela na Vitrine"]
    ent --> portaT["Porta Transportadora"]
    portaT --> tA["Adaptador da transportadora"]
    tA --> extT["API de frete"]
    portaT -.->|"só cotação"| tC["Tabela local de contingência"]
```

*Figura 1 — Portas e plugins dos adaptadores externos. Fonte: projeto Loja Aurora.*

**Leitura textual da figura:** Pedidos solicita autorização e estorno a Pagamentos. Esse serviço concentra os adaptadores de autorização, captura e estorno. Em Pós-venda, Entrega usa o adaptador da transportadora para cotar, solicitar coleta e rastrear. A Vitrine pede a cotação a Entrega antes do fechamento. Se a transportadora falhar, Entrega responde com a tabela de contingência. Se o próprio Pós-venda não responder, a Vitrine usa a cópia que guarda dessa tabela. A coleta aguarda a recuperação da transportadora.

| Aspecto | Pagamento | Transportadora |
| --- | --- | --- |
| Prazo por chamada | 3 s para autorizar | 1,5 s para cotar |
| Nova tentativa | Até 3 tentativas no total com espera exponencial, sempre com o `pedido_id` como chave de idempotência do provedor | Até 2 tentativas no total |
| Disjuntor | Abre com 50% de falhas em 20 chamadas ou 5 falhas seguidas; meio aberto depois de 30 s | Igual |
| Quando o externo está fora | Uma recusa definitiva ou falha conhecida antes da autorização libera o estoque. Um timeout sem confirmação exige conciliação pelo `pedido_id` antes de liberar a reserva | Para compras elegíveis, a cotação usa a tabela de contingência vigente. A coleta aguarda na fila até a transportadora voltar (cenário C6, incidente I4) |
| Dados sensíveis | O backend nunca recebe o número do cartão: o site e o app tokenizam direto no provedor, e o token de uso único é transitório. Ficam apenas a referência da transação e o resultado | Endereço de entrega trafega só para a transportadora contratada |
| Retorno assíncrono | *Webhook* de captura com assinatura HMAC verificada e idempotência pelo identificador do evento do provedor | *Webhook* de rastreio com a mesma proteção |

**Cotação no carrinho.** Antes do `POST /v1/pedidos`, a Vitrine pede o frete a Entrega. A Vitrine associa a cotação à conta, aos itens, às quantidades e ao destino. Guarda o identificador, o valor, a origem e o prazo de validade. Se o cliente mudar o carrinho ou o endereço, precisa confirmar uma nova cotação.

**Quando usar a tabela.** Entrega mantém a tabela de contingência com versão, vigência e faixas de CEP, peso e dimensões. Se a transportadora falhar, Entrega consulta essa tabela. Se o Pós-venda não responder, a Vitrine consulta sua cópia. A proposta é atualizar a cópia por API uma vez por dia, hipótese a validar em homologação. Uma falha de sincronização preserva a última versão válida, sem prorrogar sua vigência.

A compra é elegível para a contingência quando a tabela está vigente e cobre o destino e o pacote. A cotação gerada pela tabela vence, no máximo, junto com ela. A loja assume uma eventual diferença de custo em relação à transportadora. Sem cotação válida e com a tabela ausente, vencida ou sem cobertura, o carrinho informa que o frete está indisponível e mantém os itens. O fechamento fica bloqueado antes da reserva e da cobrança. A falha não gera frete grátis.

**Evolução proposta para `/v1`.** Hoje o [contrato](openapi.yaml) e a POC 1 usam `valor_total` para a soma dos itens. Esse significado permanece. Para pedidos com entrega, a proposta é aceitar `cotacao_id` como campo opcional no POST e acrescentar à resposta os campos opcionais `valor_frete` e `valor_a_pagar`. Pedidos consulta a cotação na Vitrine e calcula o total no servidor. Com R$ 349,90 em itens e R$ 20,00 de frete, o cliente confirma R$ 369,90 antes da autorização.

A API deve aceitar `cotacao_id` antes da atualização dos canais. Um aplicativo antigo continua com o contrato atual. O BFF só associa uma cotação se a tela permitir confirmar o total com frete. Se o canal não puder exibir esse total, a cobrança de frete fica desabilitada para ele e a compra que depender dela não avança. As POCs não executam a cotação nem implementam esses campos.

## 3.7 Plataforma de APIs

| Capacidade | Como a Loja Aurora atende |
| --- | --- |
| Gateway | Kong em modo declarativo (Parte 5) |
| Portal do desenvolvedor | Página estática gerada do `openapi.yaml` (Redoc), com guia de idempotência e mapa de erros |
| Credenciais | OAuth 2.0: *client credentials* para o marketplace e *authorization code* com PKCE para site e aplicativo |
| *Sandbox* | Ambiente de homologação com provedores simulados, para o marketplace testar sem pedido real |
| Cotas | Por consumidor no gateway, por exemplo 600 requisições por minuto para o marketplace |
| Qualidade do contrato | Spectral com o conjunto `spectral:oas` no projeto. Regras específicas de nomenclatura e de idempotência são propostas para a esteira |
| Análise de uso | Chamadas por consumidor, por versão e por código de erro, usadas na regra de desativação de versão |
| Catálogo de APIs | Cada serviço publica seu contrato no catálogo de serviços (Parte 5) |

## Referências

- [`openapi.yaml`](openapi.yaml) e [POC 1](../poc/1-api-de-pedidos/).
- Material da disciplina, Módulo 2: padrões e decisões, caso real Twitter.
- RFC 9110 (semântica do HTTP), RFC 9457 (Problem Details) e o rascunho do IETF sobre o cabeçalho `Idempotency-Key`.

## Decisão registrada

[ADR-002 — Estilo de API](../adr/ADR-002-estilo-de-api.md) · [Caso Twitter no material da disciplina](https://marco-mendes.github.io/arquitetura-software/modulo-2-apis/casos-reais/)
