# Parte 5 · Governança

Governança aqui é o conjunto de regras que todos os serviços seguem, escritas de um jeito que dá para verificar. Cada política informa a intenção, o responsável, onde ela é aplicada, a evidência e quando revisar. Os cenários guias são C3 (contrato) e C7 (rastreabilidade), e os incidentes I2 e I6.

## 5.1 Políticas de identidade

| Consumidor | Como se identifica | Escopos |
| --- | --- | --- |
| Cliente no site e no aplicativo | OAuth 2.0 *authorization code* com PKCE, no provedor de identidade (Amazon Cognito); o gateway recebe um JWT | `pedidos:leitura`, `pedidos:escrita` (só os pedidos do próprio cliente) |
| Marketplace parceiro | OAuth 2.0 *client credentials* + certificado de cliente (mTLS) | `catalogo:leitura`, `pedidos:leitura`, `pedidos:escrita` |
| Atendimento | Login corporativo (SSO) no BFF Web | `pedidos:leitura`, `pedidos:atendimento` |
| Coletores do CD | *Client credentials* por dispositivo, com certificado | `estoque:movimentacao` |
| Serviço para serviço | mTLS na rede interna | Não usa escopo de usuário; a autorização é por serviço chamador |

Uma chave de API pode identificar uma aplicação para medição de uso. O acesso a pedidos exige identidade autenticada, escopo e verificação de titularidade. Para o parceiro, a aplicação deve identificar também a conta vendedora autorizada.

O token tem validade de 1 hora para clientes e de 15 minutos para o marketplace. O gateway valida assinatura, expiração, audiência e escopo. A POC 1 mostra a resposta `401` sem token e `403` com token sem o escopo de escrita.

## 5.2 Política de limite de tráfego

| Consumidor | Limite | Por que |
| --- | --- | --- |
| Marketplace parceiro | 600 requisições por minuto | Protege o fechamento de uma integração mal feita do parceiro |
| Cliente autenticado | 60 criações de pedido por minuto por cliente | Bloqueia robôs sem afetar uma pessoa real |
| Leitura anônima de catálogo | Sem limite no gateway; a CDN absorve | A página de produto é cacheada (C1) |
| Coletores do CD | 120 por minuto por dispositivo | O coletor reenvia lotes; o limite evita tempestade de reenvio |

Quem passa do limite recebe `429` com `Retry-After`. O contador fica em Redis, para valer igual em todas as réplicas do gateway. A POC 1 mostra o `429` com um limite reduzido para a demonstração.

## 5.3 mTLS e segredo fora do código

- **mTLS** no canal do marketplace e dos coletores até o gateway, e entre o gateway e os serviços internos. Os certificados internos são emitidos por uma autoridade certificadora privada (AWS Private CA) e renovados automaticamente. Assim, mesmo dentro da rede, um serviço só aceita chamadas de quem tem certificado válido.
- **Segredos** (senha de banco, chave do provedor de pagamento, segredo de assinatura de *webhook*) ficam no AWS Secrets Manager e chegam ao contêiner como variável de ambiente no momento da implantação. Nenhum segredo vai para o Git. A esteira roda um verificador de segredos (gitleaks) e reprova o *commit* que tiver um. Na POC 1, o segredo do JWT vem da variável `GATEWAY_JWT_SECRET` e o gateway não sobe sem ela.

## 5.4 Onde fica cada política

A regra é simples: o gateway aplica o que é igual para todos e não depende do negócio. O serviço aplica o que depende do negócio.

| Política | Gateway | BFF | Serviço |
| --- | --- | --- | --- |
| Token válido (identidade) | Sim | | |
| Escopo da operação | Sim | | |
| "Este pedido é deste cliente?" | | | Pedidos compara a identidade repassada pelo gateway com o titular e verifica a permissão de atendimento |
| Limite de tráfego | Sim | | |
| Correlação (`X-Correlation-ID`) | Cria, se não vier | Propaga | Propaga e registra |
| `Idempotency-Key` | Repassa sem alterar | Repassa | Valida o cabeçalho e garante o efeito único por conta |
| Regras do pedido (quantidade, itens) | | | Sim (domínio) |
| Adaptação para versões antigas do aplicativo | | Sim | |
| mTLS | Sim (borda e saída) | Sim | Sim |

Colocar a regra "este pedido é deste cliente" no gateway exigiria que o gateway conhecesse o banco de pedidos. Colocar a validação de token em cada serviço repetiria código e abriria espaço para um serviço esquecer de validar.

## 5.5 Gateway e *backend for frontend*

```mermaid
flowchart TB
    accTitle: Rotas do gateway por canal
    accDescr: Site e atendimento usam o BFF Web. O aplicativo usa o BFF Móvel. Marketplace e coletores chegam por mTLS e seguem diretamente para as APIs autorizadas.
    web["Site e atendimento"] --> gw["Gateway Kong"]
    app["Aplicativo"] --> gw
    mkt["Marketplace"] -->|"mTLS"| gw
    cd["Coletores do CD"] -->|"mTLS"| gw
    gw -->|"site e atendimento"| bw["BFF Web"]
    gw -->|"app"| bm["BFF Móvel"]
    gw -->|"marketplace"| api["Vitrine e Pedidos"]
    gw -->|"coletores"| est["Estoque"]
    bw --> api
    bm --> api
```

*Figura 1 — Gateway e BFFs. Fonte: projeto Loja Aurora.*

**Leitura textual da figura:** o gateway valida identidade e escopo, aplica a cota e propaga a correlação. Site e atendimento usam o BFF Web com permissões distintas. O aplicativo usa o BFF Móvel. O marketplace acessa Vitrine e Pedidos sem BFF. Os coletores enviam movimentações a Estoque. O certificado de cliente identifica o parceiro ou dispositivo. Cada serviço ainda verifica se a operação é permitida sobre o recurso solicitado.

- **Gateway:** Kong em modo declarativo. Toda a configuração está num arquivo versionado no Git (`kong.yml`) e é aplicada pela esteira. Ninguém altera o gateway pela interface. A POC 1 aplica as políticas em Python. O `kong.yml` é um exemplo parcial com contador local. Ele não configura os certificados, o contador em Redis nem a verificação completa de escopo por operação.
- **BFF Móvel:** existe por causa do I5. O aplicativo envia `X-App-Version`, e o BFF entrega cada versão no formato que ela entende. O BFF não tem regra de negócio.
- **BFF Web:** junta catálogo, preço e disponibilidade numa chamada, e serve a tela do atendimento com o histórico de passos da SAGA.

O balanceador distribui as chamadas entre réplicas saudáveis do gateway. As páginas públicas ficam em cache na CDN. A disponibilidade de estoque é consultada à parte para que o cache de 60 segundos não ultrapasse a meta de 5 segundos de C2. Entre serviços, a proposta começa com biblioteca comum e mTLS. Um proxy auxiliar (*sidecar*) por tarefa e uma malha de serviços acrescentariam configuração e monitoramento. O ADR-004 define quando reavaliar essa escolha.

## 5.6 Catálogo e versionamento de serviços

Na arquitetura proposta, cada serviço terá na raiz do próprio repositório um arquivo `catalog-info.yaml` (formato do Backstage), que alimenta o catálogo de serviços:

```yaml
apiVersion: backstage.io/v1alpha1
kind: Component
metadata:
  name: servico-pedidos
  description: Fechamento de pedido e orquestração da SAGA
  annotations:
    aurora/slo: "disponibilidade 99,9% e p95 < 800 ms no POST /v1/pedidos"
    aurora/plantao: time-pedidos
spec:
  type: service
  lifecycle: production
  owner: time-pedidos
  providesApis: [api-pedidos-v1]
  consumesApis: [api-vitrine-v1, api-estoque-v1, api-pagamentos-v1]
  dependsOn: [resource:postgres-pedidos, resource:topico-pedidos]
```

| Regra | Verificação |
| --- | --- |
| Todo serviço tem dono, plantão e SLO declarados | A esteira falha se o `catalog-info.yaml` não tiver esses campos |
| APIs e eventos usam versão semântica; a versão maior aparece no caminho (`/v1`) ou no nome do evento (`.v1`) | oasdiff para OpenAPI e comparação do esquema do evento na esteira |
| Código sem uso é removido, não desligado por *flag* | Revisão trimestral das *feature flags*; *flag* com mais de 90 dias gera alerta |
| A mesma versão roda em todas as réplicas | A implantação é feita pela esteira com imagem imutável; a esteira confere a versão de todas as réplicas no fim |

## 5.7 *Logs* e métricas

**Logs:** JSON, um evento por linha, sempre com `servico`, `evento`, `correlation_id` e, quando houver, `pedido_id`. Nas POCs, o gateway e a API compartilham a correlação. SAGA, publicação e consumo também a propagam no fluxo integrado. Alguns registros internos usam apenas o pedido ou o evento. **Dados pessoais não entram no log** (LGPD): nada de CPF, e-mail, endereço ou token. O chassi mascara esses campos se aparecerem. Retenção de 30 dias.

**Métricas:** o método RED (taxa, erros e duração) em toda rota HTTP, mais métricas de negócio.

| Métrica | Para que |
| --- | --- |
| `http_requests_total` por rota e código | Taxa e erros |
| `http_request_duration_seconds` (histograma) | p95 e p99 dos cenários C1 |
| `pedidos_por_situacao_total` | Pedidos confirmados, cancelados e em `requer_intervencao` |
| `disjuntor_estado` por dependência | Saber quando o provedor de pagamento está fora |
| `sqs_mensagens_na_dlq` por fila | Alarme quando qualquer DLQ tem mensagem |
| `chamadas_por_versao_api` | Regra de desativação de versão (Parte 3) |

## 5.8 *Traces* e SLO

**Traces:** todos os serviços usam OpenTelemetry, com propagação pelo cabeçalho W3C `traceparent`. O `correlation_id` vai como atributo do *trace* e também nas mensagens de evento, para ligar a parte síncrona à assíncrona. Os *traces* vão para o AWS X-Ray por meio do OpenTelemetry Collector. Com o número do pedido, o atendimento encontra o `correlation_id` e vê o caminho inteiro: gateway, Pedidos, Estoque, Pagamentos, tópico e Pós-venda. A meta é cumprir o cenário C7 (achar onde o pedido falhou em até 5 minutos), contra os dois dias do incidente I6.

**SLOs:**

| Serviço | Indicador (SLI) | Objetivo (SLO) | Janela |
| --- | --- | --- | --- |
| Pedidos | Proporção de `POST /v1/pedidos` válidos sem erro `5xx` | 99,9% | 30 dias |
| Pedidos | p95 do `POST /v1/pedidos` | Até 800 ms | 30 dias |
| Vitrine | p95 da página de produto (origem) | Até 300 ms | 30 dias |
| Pós-venda | Nota fiscal emitida em até 10 min após a confirmação | 99% dos pedidos | 30 dias |

O indicador de disponibilidade conta requisições. Se houver 90 mil POSTs válidos em 30 dias, o orçamento de 0,1% permite até 90 respostas 5xx. Esse limite não equivale a um número fixo de minutos, porque a carga varia. O alarme dispara quando o consumo do orçamento está rápido (por exemplo, 2% do orçamento em 1 hora). Se o orçamento acabar, o time para de lançar novidades no serviço e só corrige confiabilidade até o mês virar.

## 5.9 Resumo das políticas

| Política | Responsável | Onde | Evidência | Revisão |
| --- | --- | --- | --- | --- |
| Token e escopo | Time Pedidos (dono do gateway) | Gateway | POC 1: `401` e `403` | A cada novo consumidor |
| Limite de tráfego | Time Pedidos | Gateway | POC 1: `429` | Antes da Black Friday |
| Segredo fora do código | Todos | Esteira e Secrets Manager | gitleaks na esteira; POC 1 não sobe sem a variável | Trimestral |
| Correlação e log sem dado pessoal | Dono do chassi | Chassi | POC 1 e POC 2: `correlation_id` no log | A cada versão do chassi |
| Dono e SLO por serviço | Cada time | `catalog-info.yaml` | Esteira valida os campos | Trimestral |
| Implantação só pela esteira | Todos | Esteira | Histórico da esteira | Trimestral |

A decisão de concentrar as políticas transversais no gateway declarativo e de só implantar pela esteira está no [ADR-004](../adr/ADR-004-politicas-no-gateway.md).

## Referências

- [POC 1](../poc/1-api-de-pedidos/) e [`kong.yml`](../poc/1-api-de-pedidos/gateway/kong.yml).
- Material da disciplina, Módulo 4: padrões e decisões, caso real Knight Capital.
- Google. *Site Reliability Engineering*, capítulo "Service Level Objectives".
- W3C. *Trace Context*. OWASP. *Logging Cheat Sheet*.

## Decisão registrada

[ADR-004 — Políticas no gateway](../adr/ADR-004-politicas-no-gateway.md) · [Caso Knight Capital no material da disciplina](https://marco-mendes.github.io/arquitetura-software/modulo-4-governanca/casos-reais/)
