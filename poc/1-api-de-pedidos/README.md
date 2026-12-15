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
│   └── kong.yml                a mesma política no Kong, referência para produção
├── tests/                      testes de domínio, contrato, idempotência e correlação
├── validar_contrato.py         valida o openapi.yaml
├── demo.py                     demonstração ponta a ponta
└── evidencia.md                saída das execuções
```

A dependência entre camadas é só para dentro: `api` → `aplicacao` → `dominio`, e `infra` implementa a persistência usada pela aplicação. O domínio não importa FastAPI nem SQLite.

## Como executar

Pré-requisito: Python 3.11 ou mais recente. Os comandos rodam dentro desta pasta.

```bash
python -m venv .venv
# Windows (PowerShell): .venv\Scripts\Activate.ps1
# macOS/Linux:          source .venv/bin/activate
pip install -r requirements.txt

python validar_contrato.py          # 1. valida o contrato
python -m pytest -v                 # 2. testes
python demo.py                      # 3. demonstração ponta a ponta (sobe API e gateway)
```

Opcional, com Node.js instalado: `npx @stoplight/spectral-cli lint ../../docs/openapi.yaml --ruleset ../../.spectral.yaml` faz o lint do contrato.

Para subir os serviços manualmente:

```bash
# o segredo do JWT fica fora do código, em variável de ambiente
export GATEWAY_JWT_SECRET=um-segredo-local      # PowerShell: $env:GATEWAY_JWT_SECRET="um-segredo-local"
uvicorn pedidos.api.app:app --port 8001
uvicorn gateway.app:app --port 8000
TOKEN=$(python -m gateway.emitir_token app-movel "pedidos:leitura pedidos:escrita")
curl -i -X POST http://127.0.0.1:8000/v1/pedidos \
  -H "Authorization: Bearer $TOKEN" -H "Idempotency-Key: 6f1c2a1e-0000-4000-8000-000000000001" \
  -H "Content-Type: application/json" \
  -d '{"cliente_id":"CLI-1001","canal":"app","itens":[{"sku":"LIQ-0001","quantidade":1,"preco_unitario":"349.90"}]}'
```

## Simplificações da POC

- O gateway é um processo Python pequeno com as mesmas políticas que o Kong aplicaria em produção (ver `gateway/kong.yml`). Isso deixa a POC executável sem Docker.
- O token é assinado com HS256 por um emissor local. Em produção, o provedor de identidade assina com RS256 e o gateway valida pela chave pública (JWKS).
- O limite de tráfego usa janela fixa em memória, com 5 requisições a cada 10 segundos para a demonstração. Com várias réplicas do gateway, o contador vai para um Redis.
- SQLite substitui o PostgreSQL do serviço de Pedidos.

## Origem do código

O código foi escrito para a Loja Aurora. Os padrões seguem o que as ODAs 01 (camadas), 03 (REST) e 07 (segurança na borda) e o exemplo arquitetural do Módulo 2 demonstram (Marco Mendes, [arquitetura-software](https://github.com/marco-mendes/arquitetura-software) e [odas-arquitetura-software](https://github.com/aulas-marco/odas-arquitetura-software)). Nenhum arquivo foi copiado das ODAs.
