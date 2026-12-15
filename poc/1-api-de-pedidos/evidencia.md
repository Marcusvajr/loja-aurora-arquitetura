# Evidência · POC 1 · API de Pedidos

Execução em 15/12/2026 com Python 3.13.18. Saídas copiadas do terminal, sem edição.

## 1. Contrato validado

```text
$ python validar_contrato.py
openapi.yaml: válido (OpenAPI 3.1.0, 2 caminhos, 2 operações)
```

Lint do contrato com o conjunto de regras OpenAPI do Spectral (precisa de Node.js):

```text
$ npx @stoplight/spectral-cli lint ../../docs/openapi.yaml --ruleset ../../.spectral.yaml
No results with a severity of 'error' found!
```

## 2. Testes automatizados

```text
$ python -m pytest -v -p no:warnings
============================= test session starts ==============================
platform linux -- Python 3.13.18, pytest-9.2.0, pluggy-1.7.0 -- /tmp/venv/pi/bin/python
collecting ... collected 10 items

tests/test_api_pedidos.py::test_dominio_recusa_pedido_vazio PASSED       [ 10%]
tests/test_api_pedidos.py::test_dominio_calcula_total PASSED             [ 20%]
tests/test_api_pedidos.py::test_criacao_cumpre_contrato PASSED           [ 30%]
tests/test_api_pedidos.py::test_erro_cumpre_contrato PASSED              [ 40%]
tests/test_api_pedidos.py::test_validador_de_contrato_detecta_campo_renomeado PASSED [ 50%]
tests/test_api_pedidos.py::test_mesma_chave_mesmo_pedido PASSED          [ 60%]
tests/test_api_pedidos.py::test_mesma_chave_corpo_diferente_409 PASSED   [ 70%]
tests/test_api_pedidos.py::test_sem_chave_400 PASSED                     [ 80%]
tests/test_api_pedidos.py::test_dez_cliques_concorrentes_geram_um_pedido PASSED [ 90%]
tests/test_api_pedidos.py::test_correlacao_propagada PASSED              [100%]

============================== 10 passed in 0.35s ==============================
```

## 3. Demonstração

```text
$ python demo.py

### 1. Sem token -> 401
HTTP 401
X-Correlation-ID: 3ebef5db-c97c-4c8d-885c-7b41e786024d
{
  "type": "https://loja-aurora.example/erros/token-ausente",
  "title": "TOKEN_AUSENTE",
  "status": 401,
  "detail": "Envie Authorization: Bearer <token>.",
  "codigo": "TOKEN_AUSENTE",
  "correlation_id": "3ebef5db-c97c-4c8d-885c-7b41e786024d"
}

### 2. Token sem escopo pedidos:escrita -> 403
HTTP 403
X-Correlation-ID: 0cc427bf-2e35-41de-a6e0-a05260774f5e
{
  "type": "https://loja-aurora.example/erros/escopo-insuficiente",
  "title": "ESCOPO_INSUFICIENTE",
  "status": 403,
  "detail": "O token não tem o escopo pedidos:escrita.",
  "codigo": "ESCOPO_INSUFICIENTE",
  "correlation_id": "0cc427bf-2e35-41de-a6e0-a05260774f5e"
}

### 3. Primeiro clique em Finalizar compra (Idempotency-Key ade0f191-95c3-4bce-bb14-9890f7f6b402) -> 201
HTTP 201
X-Correlation-ID: demo-clique-duplo-01
Location: /v1/pedidos/PED-9500B213CC
{
  "id": "PED-9500B213CC",
  "cliente_id": "CLI-1001",
  "canal": "app",
  "situacao": "recebido",
  "itens": [
    {
      "sku": "LIQ-0001",
      "quantidade": 1,
      "preco_unitario": "349.90"
    },
    {
      "sku": "PAN-0420",
      "quantidade": 2,
      "preco_unitario": "89.90"
    }
  ],
  "valor_total": "529.70",
  "criado_em": "2026-12-15T01:57:32.080049+00:00"
}

### 4. Segundo clique com a mesma Idempotency-Key -> 200 com o MESMO pedido
HTTP 200
X-Correlation-ID: demo-clique-duplo-01
Idempotent-Replayed: true
{
  "id": "PED-9500B213CC",
  "cliente_id": "CLI-1001",
  "canal": "app",
  "situacao": "recebido",
  "itens": [
    {
      "sku": "LIQ-0001",
      "quantidade": 1,
      "preco_unitario": "349.90"
    },
    {
      "sku": "PAN-0420",
      "quantidade": 2,
      "preco_unitario": "89.90"
    }
  ],
  "valor_total": "529.70",
  "criado_em": "2026-12-15T01:57:32.080049+00:00"
}

Mesmo pedido nas duas respostas? True

### 5. Consulta do pedido com token de leitura -> 200
HTTP 200
X-Correlation-ID: 835a0433-883c-4d7c-ad69-7cf522598328
{
  "id": "PED-9500B213CC",
  "cliente_id": "CLI-1001",
  "canal": "app",
  "situacao": "recebido",
  "itens": [
    {
      "sku": "LIQ-0001",
      "quantidade": 1,
      "preco_unitario": "349.90"
    },
    {
      "sku": "PAN-0420",
      "quantidade": 2,
      "preco_unitario": "89.90"
    }
  ],
  "valor_total": "529.70",
  "criado_em": "2026-12-15T01:57:32.080049+00:00"
}

### 6. Regra de domínio violada (quantidade 50) -> 422
HTTP 422
X-Correlation-ID: 239a6a61-3913-4881-85bd-ffd783de4c7f
{
  "type": "https://loja-aurora.example/erros/quantidade-invalida",
  "title": "Regra de pedido violada",
  "status": 422,
  "detail": "A quantidade do SKU LIQ-0001 deve ficar entre 1 e 10.",
  "codigo": "QUANTIDADE_INVALIDA",
  "correlation_id": "239a6a61-3913-4881-85bd-ffd783de4c7f"
}

### 7. Rajada de 7 consultas do marketplace (limite: 5 por 10 s, já usou 1)
requisição 1: HTTP 200  X-RateLimit-Remaining=3  Retry-After=-
requisição 2: HTTP 200  X-RateLimit-Remaining=2  Retry-After=-
requisição 3: HTTP 200  X-RateLimit-Remaining=1  Retry-After=-
requisição 4: HTTP 200  X-RateLimit-Remaining=0  Retry-After=-
requisição 5: HTTP 429  X-RateLimit-Remaining=-  Retry-After=10
requisição 6: HTTP 429  X-RateLimit-Remaining=-  Retry-After=10
requisição 7: HTTP 429  X-RateLimit-Remaining=-  Retry-After=10

### Corpo da resposta 429
HTTP 429
X-Correlation-ID: d004ed15-0175-4da6-b92d-ebda424891a0
{
  "type": "https://loja-aurora.example/erros/limite-excedido",
  "title": "LIMITE_EXCEDIDO",
  "status": 429,
  "detail": "Limite de requisições do cliente excedido.",
  "codigo": "LIMITE_EXCEDIDO",
  "correlation_id": "d004ed15-0175-4da6-b92d-ebda424891a0"
}

### 8. Correlação no log: linhas com correlation_id=demo-clique-duplo-01
[gateway.log] {"servico": "gateway", "evento": "encaminhado", "correlation_id": "demo-clique-duplo-01", "metodo": "POST", "caminho": "/v1/pedidos", "cliente": "app-movel", "status": 201, "latencia_ms": 4.6}
[gateway.log] {"servico": "gateway", "evento": "encaminhado", "correlation_id": "demo-clique-duplo-01", "metodo": "POST", "caminho": "/v1/pedidos", "cliente": "app-movel", "status": 200, "latencia_ms": 2.8}
[api.log] {"servico": "api-pedidos", "evento": "pedido_criado", "correlation_id": "demo-clique-duplo-01", "pedido_id": "PED-9500B213CC", "valor_total": "529.70"}
[api.log] {"servico": "api-pedidos", "evento": "http", "correlation_id": "demo-clique-duplo-01", "metodo": "POST", "caminho": "/v1/pedidos", "status": 201}
[api.log] {"servico": "api-pedidos", "evento": "pedido_repetido", "correlation_id": "demo-clique-duplo-01", "pedido_id": "PED-9500B213CC", "idempotency_key": "ade0f191-95c3-4bce-bb14-9890f7f6b402"}
[api.log] {"servico": "api-pedidos", "evento": "http", "correlation_id": "demo-clique-duplo-01", "metodo": "POST", "caminho": "/v1/pedidos", "status": 200}
```

## O que a evidência mostra

| Exigência do enunciado | Onde aparece |
| --- | --- |
| Contrato validado | Seção 1 e testes `test_*_cumpre_contrato` |
| Mesmo pedido para a mesma `Idempotency-Key` | Passos 3 e 4 da demonstração e teste dos 10 cliques concorrentes |
| Respostas `401`, `403`, `429` e `200` | Passos 1, 2, 7 e 4/5 |
| Correlação no log | Passo 8: o mesmo `correlation_id` aparece no log do gateway e da API |
