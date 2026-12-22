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

| Alternativa | Compatibilidade | Consulta e cache | Custo para o parceiro | Efeito único | Trabalho da equipe |
| --- | --- | --- | --- | --- | --- |
| REST | O OpenAPI permite comparar versões e detectar campos removidos. | O catálogo público admite cache por GET. Pedidos pessoais exigem resposta privada. | O parceiro utiliza um cliente HTTP comum e precisa manter a chave nas novas tentativas. | A `Idempotency-Key` vai no cabeçalho e aparece no contrato. | Usa bibliotecas HTTP comuns. A equipe mantém o contrato e os BFFs. |
| GraphQL | É possível marcar campos antigos como obsoletos antes da remoção. | O cache precisa distinguir as consultas, as variáveis e o acesso de cada usuário. | O parceiro escolhe os campos, mas precisa conhecer o esquema e os limites de consulta. | A chave vai como argumento de cada mutação, por convenção da equipe. | A equipe mantém resolvedores e limites de complexidade das consultas. |
| gRPC | O Protobuf permite adicionar campos se a numeração existente for preservada. | O cliente precisa implementar uma estratégia específica para reaproveitar respostas. | A integração exige suporte a HTTP/2 e ferramentas para trabalhar com o contrato. | A chave vai em metadados, e cada serviço precisa tratá-la. | A equipe gera código e precisa de um tradutor para o navegador. |
| Integração atual | Uma renomeação pode passar despercebida até o aplicativo antigo tentar ler a resposta. | A política de cache de cada rota depende de como ela foi implementada. | Evita uma migração imediata, mas mantém o risco de incompatibilidade do incidente I5. | Não há chave. O clique duplo do incidente I2 continua possível. | Nenhum trabalho agora. As correções de compatibilidade continuam manuais. |
| WebSocket | Cada tipo de mensagem precisa de regras de evolução. | O cache HTTP convencional não reutiliza as mensagens de uma conexão aberta. | O parceiro precisa reconectar e recuperar as atualizações perdidas. | A aplicação precisa numerar as mensagens e controlar as confirmações. | A equipe opera conexões abertas e a reconexão dos clientes. |

Para a Aurora, a compatibilidade com aplicativos antigos e o custo de integração do marketplace pesam mais que a flexibilidade de consultar campos individuais. Em troca, a equipe precisa manter as versões em paralelo durante a migração.

## Decisão

Adotar **REST com OpenAPI**. A equipe propõe o contrato antes da implementação e aplica as seguintes regras.

- Na mesma versão, aceitar apenas mudanças aditivas compatíveis. Validar a resposta e comparar o contrato com a versão publicada.
- Publicar mudanças incompatíveis em uma nova versão maior. Anunciar a migração com `Deprecation` e `Sunset`. Manter a anterior por pelo menos seis meses e só retirá-la quando receber menos de 2% das chamadas (C3).
- Exigir `Idempotency-Key` em todo POST de criação. Em Pedidos, a chave vale por conta. Se a resposta se perder, o cliente repete a chave e o corpo. Alterar o corpo com a mesma chave gera `409`.
- Retornar erros em Problem Details com `codigo` estável e identificador de correlação.

Em 2018, a **API do Twitter** substituiu conexões contínuas por uma integração que exigia do consumidor um endereço público para receber eventos. Isso transferiu custo operacional para quem dependia do contrato. Na Aurora, o marketplace tem calendário próprio, e versões antigas do aplicativo continuam instaladas. Por isso a retirada de uma versão depende tanto do aviso prévio quanto do uso observado no gateway.

## Consequências

- **Positivas:** contrato verificável por ferramenta, cache na CDN para o catálogo e uma forma única de idempotência para o site, o aplicativo, o marketplace e os coletores.
- **Negativas:** o aplicativo pode buscar mais dados do que precisa. Os BFFs compensam isso, mas são mais dois componentes para manter. Manter duas versões maiores ao mesmo tempo custa esforço.
- **Trabalho adicional:** oasdiff e Spectral na esteira, portal do desenvolvedor gerado do contrato e armazenamento das chaves de idempotência por 24 horas.
- **Risco aceito:** um consumidor que não segue a regra do leitor tolerante pode quebrar com um campo novo. O portal documenta a regra e o *sandbox* permite testar antes.

## Evidências

- [Caso Twitter no Módulo 2](https://marco-mendes.github.io/arquitetura-software/modulo-2-apis/casos-reais/) e [aplicação à Loja Aurora](../docs/3-apis-e-integracoes.md).
- [`docs/openapi.yaml`](../docs/openapi.yaml) válido na especificação OpenAPI 3.1.
- Na [execução da POC 1](../poc/1-api-de-pedidos/evidencia.md), dez chamadas simultâneas criaram um pedido. Os [testes](../poc/1-api-de-pedidos/tests/test_api_pedidos.py) também distinguem falha de comunicação (`502`) de prazo esgotado (`504`). Quando a resposta se perde após a gravação, o reenvio devolve o pedido original com `200`.
- O teste de campo renomeado cobre uma resposta incompatível. A comparação automática entre versões e a retenção das chaves por 24 horas ainda dependem da esteira e da persistência de produção. A POC usa SQLite em memória.

## Revisão

Os limites abaixo são hipóteses para orientar a revisão.

- O aplicativo precisa de mais de três chamadas por tela mesmo com o BFF. Medir quantas dessas chamadas uma consulta GraphQL eliminaria.
- O tráfego interno supera 500 chamadas síncronas por segundo ou o tempo de rede compromete C1. Comparar REST e gRPC com a mesma carga.
- O acompanhamento de pedidos precisa de atualização em tempo real. Avaliar SSE para avisos unidirecionais e WebSocket se houver troca contínua nos dois sentidos.
