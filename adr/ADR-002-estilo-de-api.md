# ADR-002 — REST com contrato OpenAPI, evolução só aditiva e Idempotency-Key

**Estado:** aceita

**Data:** 2026-12-14

## Contexto

A Loja Aurora expõe o backend para o site, o aplicativo, o marketplace parceiro e os coletores do centro de distribuição. Dois incidentes vieram da fronteira de API: o pedido duplicado por clique duplo (I2) e o aplicativo antigo que parou de exibir pedidos quando um campo mudou de nome (I5). O marketplace e as versões antigas do aplicativo são consumidores que a loja não consegue atualizar à força. Este registro decide o estilo de interação e as regras do contrato. A escolha do gateway fica no ADR-004.

## Forças

- **C3 · Evolução de contrato:** nenhuma mudança pode quebrar um consumidor que já está em produção.
- **C5 · Efeito único:** repetir uma requisição não pode gerar um segundo pedido nem uma segunda autorização.
- **C1 · Pico:** as consultas de catálogo precisam ser cacheáveis na CDN.
- **Interoperabilidade:** o marketplace usa outra linguagem e outro time, e precisa integrar só com a documentação.
- **Custo para a equipe:** três times, sem equipe dedicada à operação da plataforma.

## Alternativas

| Alternativa | Compatibilidade | Consulta e cache | Custo para o parceiro |
| --- | --- | --- | --- |
| REST | O OpenAPI permite comparar versões e detectar campos removidos. | O catálogo público admite cache por GET. Pedidos pessoais exigem resposta privada. | O parceiro utiliza um cliente HTTP comum e precisa manter a chave nas novas tentativas. |
| GraphQL | É possível marcar campos antigos como obsoletos antes da remoção. | O cache precisa distinguir as consultas, as variáveis e o acesso de cada usuário. | O parceiro escolhe os campos, mas precisa conhecer o esquema e os limites de consulta. |
| gRPC | O Protobuf permite adicionar campos se a numeração existente for preservada. | O cliente precisa implementar uma estratégia específica para reaproveitar respostas. | A integração exige suporte a HTTP/2 e ferramentas para trabalhar com o contrato. |
| Integração atual | Uma renomeação pode passar despercebida até o aplicativo antigo tentar ler a resposta. | A política de cache de cada rota depende de como ela foi implementada. | Evita uma migração imediata, mas mantém o risco de incompatibilidade do incidente I5. |
| WebSocket | Cada tipo de mensagem precisa de regras de evolução. | O cache HTTP convencional não reutiliza as mensagens de uma conexão aberta. | O parceiro precisa reconectar e recuperar as atualizações perdidas. |

Para a Aurora, a compatibilidade com aplicativos antigos e o custo de integração do marketplace pesam mais que a flexibilidade de consultar campos individuais. Em troca, a equipe precisa manter as versões em paralelo durante a migração.

## Decisão

Adotar **REST com contrato OpenAPI escrito antes do código**, com as regras:

- dentro de uma versão maior, só mudanças aditivas, verificadas na esteira;
- mudança incompatível só como nova versão maior, publicada em paralelo, com cabeçalhos `Deprecation` e `Sunset` e prazo mínimo de 6 meses;
- `Idempotency-Key` obrigatória em todo POST que cria recurso;
- erros em Problem Details com `codigo` estável.

O caso da **API do Twitter** é o argumento. Por anos, o Twitter foi moldado por clientes de terceiros que viviam do contrato publicado. Em 2012, a versão 1.1 restringiu o acesso. Em agosto de 2018, a troca das APIs de fluxo contínuo pela Account Activity API mudou o próprio estilo de interação: quem recebia eventos por conexão aberta passou a precisar de endereço público, certificado e disponibilidade permanente, e produtos como o Favstar fecharam por não conseguir arcar com isso. O caso mostra que, para quem consome, uma API é uma dependência que ele não controla, e que mudar o estilo ou o contrato tem custo alto para o consumidor. A Loja Aurora está do lado de quem publica: o marketplace e o aplicativo antigo dependem dela como os clientes de terceiros dependiam do Twitter. Por isso o contrato é tratado como promessa pública, com regra de evolução escrita, verificação automática e prazo de desativação conhecido. O caso também pesa contra trocar de estilo depois. Escolher um estilo simples e estável agora é mais barato do que migrar os consumidores mais tarde.

## Consequências

- **Positivas:** contrato verificável por ferramenta, cache na CDN para o catálogo e uma forma única de idempotência para o site, o aplicativo, o marketplace e os coletores.
- **Negativas:** o aplicativo pode buscar mais dados do que precisa. Os BFFs compensam isso, mas são mais dois componentes para manter. Manter duas versões maiores ao mesmo tempo custa esforço.
- **Trabalho adicional:** oasdiff e Spectral na esteira, portal do desenvolvedor gerado do contrato e armazenamento das chaves de idempotência por 24 horas.
- **Risco aceito:** um consumidor que não segue a regra do leitor tolerante pode quebrar com um campo novo. O portal documenta a regra e o *sandbox* permite testar antes.

## Evidências

- [Caso Twitter no Módulo 2](https://marco-mendes.github.io/arquitetura-software/modulo-2-apis/casos-reais/) e [aplicação à Loja Aurora](../docs/3-apis-e-integracoes.md).
- [`docs/openapi.yaml`](../docs/openapi.yaml) válido na especificação OpenAPI 3.1.
- [POC 1](../poc/1-api-de-pedidos/evidencia.md): respostas validadas contra o contrato, 10 cliques simultâneos com a mesma chave geram 1 pedido, e o teste de contrato detecta a renomeação de um campo.

## Revisão

Reavaliar se:

- o aplicativo precisar de mais de três chamadas para montar uma tela, mesmo com o BFF (sinal a favor de GraphQL no BFF Móvel);
- o volume de chamadas internas síncronas passar de 500 por segundo, ou a latência entre serviços pesar no p95 do cenário C1 (sinal a favor de gRPC internamente);
- o acompanhamento em tempo real virar requisito de negócio (sinal a favor de WebSocket ou SSE).
