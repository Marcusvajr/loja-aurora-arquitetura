# Parte 3 · APIs e integrações

Esta parte define que tipo de API cada consumidor recebe, o estilo de interação, o contrato da API de Pedidos, o mapa de erros, as regras de evolução do contrato, os adaptadores dos sistemas externos e a plataforma de APIs. Os cenários guias são C3 (evolução de contrato), C5 (efeito único) e C6 (falha externa).

## 3.1 Tipos de API por consumidor

| Consumidor | Tipo de API | Estilo | Por que |
| --- | --- | --- | --- |
| Site | Web, por um *backend for frontend* (BFF Web) | REST/JSON | Páginas de produto cacheáveis em CDN; o BFF junta catálogo, preço e disponibilidade em uma chamada |
| Aplicativo | Móvel, por um BFF Móvel | REST/JSON | Versões antigas continuam instaladas (I5); o BFF traduz o contrato interno para cada versão do app |
| Marketplace parceiro | Integração com parceiro, pela API pública | REST/JSON com OpenAPI | Consumidor que a loja não controla: precisa de contrato publicado, chave, cota e *sandbox* |
| Coletores do centro de distribuição | Dispositivo (IoT de borda) | REST/JSON com operações idempotentes e envio em lote | A rede Wi-Fi do CD cai; o coletor guarda as leituras e reenvia o lote com a mesma chave |
| Atendimento | Web interna, pelo BFF Web com escopo de atendimento | REST/JSON | Consulta de pedido e da trilha de passos da SAGA (I6) |
| Provedor de pagamento e transportadora (de volta para a loja) | Integração por *webhook* | REST/JSON recebido, com assinatura HMAC | Avisos assíncronos (captura confirmada, objeto entregue) |
| Serviços internos entre si | Interna | REST/JSON e eventos | Poucas chamadas síncronas (Pedidos → Estoque e Pagamentos); o restante é evento (Parte 6) |

Todos os canais externos passam pelo gateway (Parte 5). Os BFFs ficam atrás do gateway e não têm regra de negócio: só agregam e adaptam.

## 3.2 Estilo de interação

| Critério | REST | gRPC | GraphQL | WebSocket |
| --- | --- | --- | --- | --- |
| Consumidor externo que a loja não controla | Bom: HTTP comum, OpenAPI, ferramentas em toda linguagem | Ruim: exige HTTP/2 e código gerado no parceiro | Médio: flexível, mas o parceiro precisa aprender o esquema | Ruim: conexão persistente para um fluxo de requisição e resposta |
| Cache na CDN (C1) | Bom: GET com `Cache-Control` e `ETag` | Ruim | Ruim: quase tudo é POST | Não se aplica |
| Efeito único (C5) | Bom: `Idempotency-Key` em cabeçalho, prática conhecida | Possível, com metadado | Possível, por mutação | Difícil |
| Evolução sem quebrar (C3) | Bom com regras aditivas e verificação de contrato | Bom: Protobuf tolera campo novo | Bom: campos novos não quebram consultas antigas | Depende do formato da mensagem |
| Custo para a equipe | Baixo: já é o que a equipe usa | Médio | Médio a alto: resolvedores, limite de complexidade de consulta | Médio |

**Escolha:** REST com contrato OpenAPI para todas as APIs externas e internas. gRPC, GraphQL e WebSocket ficam fora por enquanto. O acompanhamento do pedido no aplicativo usa notificação *push* mais consulta com `ETag`, em vez de conexão aberta. A decisão está no [ADR-002](../adr/ADR-002-estilo-de-api.md).

## 3.3 Contrato da API de Pedidos

O contrato está em [`openapi.yaml`](openapi.yaml) (OpenAPI 3.1) e foi escrito antes do código. A [POC 1](../poc/1-api-de-pedidos/) o implementa e valida cada resposta contra ele nos testes.

| Operação | O que faz | Respostas |
| --- | --- | --- |
| `POST /v1/pedidos` | Cria um pedido. Exige `Idempotency-Key`. | `201` criado, `200` repetição da mesma chave, `400`, `401`, `403`, `409`, `422`, `429`, `503`, `504` |
| `GET /v1/pedidos/{pedido_id}` | Consulta um pedido | `200`, `401`, `403`, `404`, `429` |

Decisões do contrato:

- **`Idempotency-Key` obrigatória no POST.** O aplicativo e o site geram um UUID quando o cliente abre a tela de confirmação e reenviam o mesmo valor em qualquer nova tentativa. A mesma chave com o mesmo corpo devolve o pedido original com `200` e o cabeçalho `Idempotent-Replayed: true`. Isso resolve o incidente I2 na borda. A POC mostra 10 cliques simultâneos gerando 1 pedido.
- **Dinheiro como texto** (`"349.90"`), para evitar erro de arredondamento de ponto flutuante entre linguagens.
- **`situacao` com valores extensíveis.** O contrato avisa que valores novos podem aparecer e que o consumidor deve tratar valor desconhecido como "em processamento".
- **Erros no formato Problem Details (RFC 9457)**, com um campo `codigo` estável para o consumidor tratar e o `correlation_id` para o atendimento rastrear (I6).

## 3.4 Mapa de erros

| HTTP | `codigo` | Quem gera | Quando | O que o consumidor faz |
| --- | --- | --- | --- | --- |
| 400 | `IDEMPOTENCY_KEY_AUSENTE` | API | POST sem `Idempotency-Key` | Corrigir o cliente; não repetir |
| 401 | `TOKEN_AUSENTE`, `TOKEN_INVALIDO` | Gateway | Sem token, token expirado ou assinatura inválida | Renovar o token e repetir |
| 403 | `ESCOPO_INSUFICIENTE` | Gateway | Token sem o escopo da operação | Não repetir; pedir o escopo |
| 403 | `PEDIDO_DE_OUTRO_CLIENTE` | API | Cliente tentando ver pedido que não é dele | Não repetir |
| 404 | `PEDIDO_NAO_ENCONTRADO` | API | Pedido inexistente | Não repetir |
| 409 | `IDEMPOTENCY_KEY_REUTILIZADA` | API | Mesma chave com corpo diferente | Gerar nova chave só se for uma nova compra |
| 422 | `CORPO_INVALIDO` | API | Corpo fora do esquema | Corrigir o corpo |
| 422 | `PEDIDO_SEM_ITENS`, `QUANTIDADE_INVALIDA`, `SKU_REPETIDO`, `PRECO_INVALIDO` | API (domínio) | Regra de pedido violada | Mostrar a mensagem ao cliente |
| 429 | `LIMITE_EXCEDIDO` | Gateway | Cota do consumidor estourada | Esperar o tempo de `Retry-After` |
| 503 | `SERVICO_INDISPONIVEL` | API | Dependência obrigatória fora do ar | Repetir com a mesma chave, com espera exponencial |
| 504 | `UPSTREAM_INDISPONIVEL` | Gateway | A API não respondeu no prazo de 2 s | Repetir com a mesma chave |

A POC 1 implementa todos os códigos da tabela, menos `PEDIDO_DE_OUTRO_CLIENTE` e `SERVICO_INDISPONIVEL`. O primeiro depende do cadastro de clientes e o segundo das dependências reais do serviço, que a POC não tem.

Regra geral: erros `4xx` não são repetidos, exceto `401` (depois de renovar o token) e `429` (depois do `Retry-After`). Erros `5xx` podem ser repetidos com a mesma `Idempotency-Key`, que garante que a repetição não cria um segundo pedido.

## 3.5 Evolução do contrato

O incidente I5 aconteceu porque um campo foi renomeado e a versão antiga do aplicativo parou de exibir pedidos. As regras abaixo atendem o cenário C3.

| Regra | Como é garantida |
| --- | --- |
| Dentro de `/v1`, só mudanças aditivas: campo novo opcional, valor novo de enumeração, operação nova | Comparação automática do `openapi.yaml` novo com o publicado (oasdiff) na esteira; mudança incompatível reprova o *build* |
| Nenhum campo é removido ou renomeado em `/v1` | Mesma verificação e teste de contrato na POC 1 (`test_validador_de_contrato_detecta_campo_renomeado`) |
| Consumidores ignoram campos desconhecidos (leitor tolerante) | Diretriz do portal do desenvolvedor e geração de cliente com `additionalProperties` liberado |
| Mudança incompatível vira `/v2`, publicada em paralelo | Gateway roteia `/v1` e `/v2` para versões diferentes |
| A versão antiga recebe os cabeçalhos `Deprecation` e `Sunset` e é mantida por no mínimo 6 meses ou até menos de 2% das chamadas | Métrica de chamadas por versão e por consumidor no gateway |
| O BFF Móvel absorve diferenças entre versões do aplicativo | O aplicativo envia `X-App-Version`; o BFF adapta a resposta |

## 3.6 Adaptadores de pagamento e transportadora

Os módulos de Pagamentos e de Entrega seguem portas e adaptadores com um núcleo estável e um plugin por provedor (microkernel, Parte 2). O núcleo define o contrato. Cada plugin traduz o contrato para a API do provedor e funciona como camada anticorrupção: o modelo do provedor não vaza para o resto do backend.

```mermaid
flowchart LR
    ped["Pedidos (SAGA)"] --> portaP["Porta: ProvedorPagamento<br/>autorizar · capturar · estornar"]
    portaP --> pA["Plugin provedor A"]
    portaP --> pB["Plugin provedor B (futuro)"]
    ent["Entrega"] --> portaT["Porta: Transportadora<br/>cotar · solicitar coleta · rastrear"]
    portaT --> tA["Plugin transportadora A"]
    portaT --> tC["Plugin de contingência<br/>(tabela de frete local)"]
    pA --> extP["API do provedor"]
    tA --> extT["API da transportadora"]
```

**Texto alternativo:** Pedidos usa a porta ProvedorPagamento, implementada por um plugin do provedor A e, no futuro, do provedor B. Entrega usa a porta Transportadora, implementada pelo plugin da transportadora A e por um plugin de contingência com tabela de frete local. Só os plugins falam com as APIs externas.

*Figura 1 — Portas e plugins dos adaptadores externos. Fonte: autor.*

**Leitura textual da figura:** o módulo de Pedidos conversa com uma porta chamada ProvedorPagamento, que tem três operações: autorizar, capturar e estornar. Essa porta é implementada pelo plugin do provedor A, e um provedor B pode entrar depois sem mudar Pedidos. O módulo de Entrega conversa com a porta Transportadora, com as operações cotar, solicitar coleta e rastrear. Ela tem o plugin da transportadora A e um plugin de contingência que calcula o frete por uma tabela local. Só os plugins chamam as APIs externas.

| Aspecto | Pagamento | Transportadora |
| --- | --- | --- |
| Prazo por chamada | 3 s para autorizar | 1,5 s para cotar |
| Nova tentativa | Até 3 vezes com espera exponencial, sempre com o `pedido_id` como chave de idempotência do provedor | Até 2 vezes |
| Disjuntor | Abre com 50% de falhas em 20 chamadas ou 5 falhas seguidas; meio aberto depois de 30 s | Igual |
| Quando o externo está fora | O pedido é cancelado com estoque liberado e o cliente pode tentar de novo (POC 2) | **A compra continua:** a cotação usa a tabela de contingência e a coleta fica numa fila até a transportadora voltar (cenário C6, incidente I4) |
| Dados sensíveis | O backend nunca recebe o número do cartão: o site e o app tokenizam direto no provedor, e o backend guarda só o token e o código de autorização | Endereço de entrega trafega só para a transportadora contratada |
| Retorno assíncrono | *Webhook* de captura com assinatura HMAC verificada e idempotência pelo identificador do evento do provedor | *Webhook* de rastreio com a mesma proteção |

A diferença entre as duas linhas de "quando o externo está fora" é proposital. Sem pagamento autorizado não há venda, então o pedido não pode seguir. Sem cotação da transportadora, a loja aceita o risco de cobrar um frete de tabela um pouco diferente do real para não parar a venda, que foi exatamente o que aconteceu nos 40 minutos do incidente I4.

## 3.7 Plataforma de APIs

| Capacidade | Como a Loja Aurora atende |
| --- | --- |
| Gateway | Kong em modo declarativo (Parte 5) |
| Portal do desenvolvedor | Página estática gerada do `openapi.yaml` (Redoc), com guia de idempotência e mapa de erros |
| Credenciais | OAuth 2.0: *client credentials* para o marketplace e *authorization code* com PKCE para site e aplicativo |
| *Sandbox* | Ambiente de homologação com provedores simulados, para o marketplace testar sem pedido real |
| Cotas | Por consumidor no gateway, por exemplo 600 requisições por minuto para o marketplace |
| Qualidade do contrato | Spectral com regras da casa (nomes em português, Problem Details, `Idempotency-Key` em todo POST) na esteira |
| Análise de uso | Chamadas por consumidor, por versão e por código de erro, usadas na regra de desativação de versão |
| Catálogo de APIs | Cada serviço publica seu contrato no catálogo de serviços (Parte 5) |

## Referências

- [`openapi.yaml`](openapi.yaml) e [POC 1](../poc/1-api-de-pedidos/).
- Material da disciplina, Módulo 2: padrões e decisões, caso real Twitter.
- RFC 9110 (semântica do HTTP), RFC 9457 (Problem Details) e o rascunho do IETF sobre o cabeçalho `Idempotency-Key`.
