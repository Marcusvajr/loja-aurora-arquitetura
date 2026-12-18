# POC 1 · API de Pedidos

API em camadas que cumpre o [`openapi.yaml`](../../docs/openapi.yaml), com a regra de pedido na camada de domínio, atrás de um gateway que aplica identidade, escopo, limite de tráfego e correlação.

Decisões relacionadas: [Parte 3](../../docs/3-apis-e-integracoes.md), [Parte 5](../../docs/5-governanca.md), [ADR-002](../../adr/ADR-002-estilo-de-api.md) e [ADR-004](../../adr/ADR-004-politicas-no-gateway.md).

## Estrutura

```text
1-api-de-pedidos/
├── pedidos/
│   ├── api/app.py              apresentação: rotas HTTP, Problem Details, correlação
│   ├── aplicacao/criar_pedido.py   caso de uso com Idempotency-Key
│   ├── dominio/pedido.py       regras do pedido (sem dependência de framework)
│   └── infra/repositorio.py    persistência em SQLite
├── gateway/
│   ├── app.py                  gateway: JWT (401), escopo (403), limite (429), correlação
│   ├── politicas.yaml          políticas declarativas do gateway
│   ├── emitir_token.py         simula o provedor de identidade
│   └── kong.yml                exemplo parcial de configuração do Kong
├── tests/                      testes de domínio, contrato, idempotência e correlação
├── validar_contrato.py         valida o openapi.yaml
├── demo.py                     demonstração ponta a ponta
└── evidencia.md                saída das execuções
```

A dependência entre camadas é só para dentro: `api` → `aplicacao` → `dominio`, e `infra` implementa a persistência usada pela aplicação. O domínio não importa FastAPI nem SQLite.

## Como executar

Use Python 3.13, versão usada na validação. Execute nesta pasta. No PowerShell, use os comandos abaixo. No Linux ou macOS, troque a linha de ativação por `source .venv/bin/activate`.

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python validar_contrato.py
python -m pytest -v --no-header
python demo.py
```

Opcional, com Node.js instalado: `npx @stoplight/spectral-cli lint ../../docs/openapi.yaml --ruleset ../../.spectral.yaml` faz o lint do contrato.

O `demo.py` cria um segredo temporário e usa as portas locais 8000 e 8001. Deixe essas portas livres. O contador começa com a primeira chamada por conta. Os testes concorrentes usam a API diretamente para separar idempotência do limite de tráfego.

Para testar manualmente em Bash, execute cada Uvicorn em um terminal diferente e o cliente em um terceiro. Ative o ambiente nos três. Defina o mesmo segredo temporário nos terminais do gateway e do cliente, sem gravá-lo no Git.

```bash
# o segredo do JWT fica fora do código, em variável de ambiente
read -rs GATEWAY_JWT_SECRET && export GATEWAY_JWT_SECRET
uvicorn pedidos.api.app:app --port 8001
uvicorn gateway.app:app --port 8000
TOKEN=$(python -m gateway.emitir_token CLI-1001 "pedidos:leitura pedidos:escrita")
curl -i -X POST http://127.0.0.1:8000/v1/pedidos \
  -H "Authorization: Bearer $TOKEN" -H "Idempotency-Key: 6f1c2a1e-0000-4000-8000-000000000001" \
  -H "Content-Type: application/json" \
  -d '{"cliente_id":"CLI-1001","canal":"app","itens":[{"sku":"LIQ-0001","quantidade":1,"preco_unitario":"349.90"}]}'
```

## Falhas entre o gateway e a API

O gateway faz uma chamada por requisição. Uma falha de comunicação, como a recusa da conexão, gera `502`. O tempo esgotado gera `504`. O teste de reenvio simula a perda da resposta depois que a API gravou o pedido. Ao repetir o POST com a mesma conta, chave e corpo, o cliente recebe o pedido original com `200` e `Idempotent-Replayed: true`.

Para conferir apenas esses cenários, execute `python -m pytest -v -k "distingue_falhas or reenvio_apos"` nesta pasta. Os testes simulam a falha de rede. A gravação e a consulta usam a API e o SQLite da POC.

Na demonstração, o cliente e o gateway acessam os serviços locais diretamente. Se o gateway apontar para um servidor externo, o cliente HTTP continua usando as configurações de proxy do ambiente.

## Simplificações da POC

- O gateway é um processo Python pequeno que usa `gateway/politicas.yaml`. O arquivo `gateway/kong.yml` ilustra plugins e rotas, sem configurar toda a autenticação de produção. Isso deixa a POC executável sem Docker.
- O token é assinado com HS256 por um emissor local. Em produção, o provedor de identidade assina com RS256 e o gateway valida pela chave pública (JWKS).
- O limite de tráfego usa janela fixa em memória, com 5 requisições a cada 10 segundos para a demonstração. Com várias réplicas do gateway, o contador vai para um Redis.
- A API é interna. O gateway descarta cabeçalhos de identidade externos e deriva o cliente e a permissão de atendimento do token. A API compara o titular antes de criar ou consultar. A consulta de terceiros exige leitura e atendimento. Em produção, a API só aceitaria o gateway ou BFF autenticado por mTLS.
- No simulador, cada conta representa um cliente. A delegação do marketplace e a consulta do preço real à Vitrine ficam fora do teste. O valor usado é fictício.
- SQLite em memória substitui o PostgreSQL. A chave fica vinculada à conta até o processo terminar. O prazo de 24 h é a política proposta para produção.

## Origem do código

O código foi escrito para a Loja Aurora. Os padrões seguem o que as ODAs 01 (camadas), 03 (REST) e 07 (segurança na borda) e o exemplo arquitetural do Módulo 2 demonstram (Marco Mendes, [arquitetura-software](https://github.com/marco-mendes/arquitetura-software) e [odas-arquitetura-software](https://github.com/aulas-marco/odas-arquitetura-software)). Nenhum arquivo foi copiado das ODAs.
