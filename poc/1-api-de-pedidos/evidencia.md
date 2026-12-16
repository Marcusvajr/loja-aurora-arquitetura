# Evidência · POC 1 · API de Pedidos

Execução local em 14/12/2026 (horário de Brasília), Windows e Python 3.13.17. Saídas capturadas com `python verificar.py` na raiz. Os identificadores, horários, tamanhos e tempos de execução podem variar.

## Contrato OpenAPI

```text
$ python validar_contrato.py
openapi.yaml: válido (OpenAPI 3.1.0, 2 caminhos, 2 operações)
```

## Testes automatizados

```text
$ python -m pytest -v --no-header
============================= test session starts =============================
collecting ... collected 15 items

tests/test_api_pedidos.py::test_dominio_recusa_pedido_vazio PASSED       [  6%]
tests/test_api_pedidos.py::test_dominio_calcula_total PASSED             [ 13%]
tests/test_api_pedidos.py::test_criacao_cumpre_contrato PASSED           [ 20%]
tests/test_api_pedidos.py::test_erro_cumpre_contrato PASSED              [ 26%]
tests/test_api_pedidos.py::test_validador_de_contrato_detecta_campo_renomeado PASSED [ 33%]
tests/test_api_pedidos.py::test_mesma_chave_mesmo_pedido PASSED          [ 40%]
tests/test_api_pedidos.py::test_mesma_chave_corpo_diferente_409 PASSED   [ 46%]
tests/test_api_pedidos.py::test_sem_chave_400 PASSED                     [ 53%]
tests/test_api_pedidos.py::test_dez_cliques_concorrentes_geram_um_pedido PASSED [ 60%]
tests/test_api_pedidos.py::test_correlacao_propagada PASSED              [ 66%]
tests/test_api_pedidos.py::test_pedido_so_do_titular_ou_atendimento PASSED [ 73%]
tests/test_api_pedidos.py::test_tamanho_da_chave[curta] PASSED           [ 80%]
tests/test_api_pedidos.py::test_tamanho_da_chave[xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx] PASSED [ 86%]
tests/test_api_pedidos.py::test_entrada_respeita_esquema PASSED          [ 93%]
tests/test_api_pedidos.py::test_gateway_exige_token_escopo_e_limita_por_conta PASSED [100%]

============================= 15 passed in 2.26s ==============================
```

## Demonstração

```text
$ python demo.py

### 1. Sem token -> 401
HTTP 401
X-Correlation-ID: 79976bf2-83af-49b1-ac53-e1d4cd8b5762
{
  "type": "https://loja-aurora.example/erros/token-ausente",
  "title": "TOKEN_AUSENTE",
  "status": 401,
  "detail": "Envie Authorization: Bearer <token>.",
  "codigo": "TOKEN_AUSENTE",
  "correlation_id": "79976bf2-83af-49b1-ac53-e1d4cd8b5762"
}

### 2. Token sem escopo pedidos:escrita -> 403
HTTP 403
X-Correlation-ID: 92c47c8d-5de9-4c7f-bd50-dc9aada66aad
{
  "type": "https://loja-aurora.example/erros/escopo-insuficiente",
  "title": "ESCOPO_INSUFICIENTE",
  "status": 403,
  "detail": "O token não tem o escopo pedidos:escrita.",
  "codigo": "ESCOPO_INSUFICIENTE",
  "correlation_id": "92c47c8d-5de9-4c7f-bd50-dc9aada66aad"
}

### 3. Primeiro clique em Finalizar compra (Idempotency-Key f4ff4970-f07b-41b9-a635-680d9af05697) -> 201
HTTP 201
X-Correlation-ID: demo-clique-duplo-01
Location: /v1/pedidos/PED-B637BA318C
{
  "id": "PED-B637BA318C",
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
  "criado_em": "2026-12-15T02:36:06.226237+00:00"
}

### 4. Segundo clique com a mesma Idempotency-Key -> 200 com o MESMO pedido
HTTP 200
X-Correlation-ID: demo-clique-duplo-01
Idempotent-Replayed: true
{
  "id": "PED-B637BA318C",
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
  "criado_em": "2026-12-15T02:36:06.226237+00:00"
}

Mesmo pedido nas duas respostas? True

### 5. Consulta do pedido com token de leitura -> 200
HTTP 200
X-Correlation-ID: 9dc6fa87-9dc1-42a0-ae39-9dbfb929a8c2
{
  "id": "PED-B637BA318C",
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
  "criado_em": "2026-12-15T02:36:06.226237+00:00"
}

### 6. Regra de domínio violada (quantidade 50) -> 422
HTTP 422
X-Correlation-ID: c42a10fb-dcdd-4108-b37f-33eff6f6266f
{
  "type": "https://loja-aurora.example/erros/quantidade-invalida",
  "title": "Regra de pedido violada",
  "status": 422,
  "detail": "A quantidade do SKU LIQ-0001 deve ficar entre 1 e 10.",
  "codigo": "QUANTIDADE_INVALIDA",
  "correlation_id": "c42a10fb-dcdd-4108-b37f-33eff6f6266f"
}

### 7. Rajada de 7 consultas do cliente (limite de 5 por 10 s)
requisição 1: HTTP 200  X-RateLimit-Remaining=1  Retry-After=-
requisição 2: HTTP 200  X-RateLimit-Remaining=0  Retry-After=-
requisição 3: HTTP 429  X-RateLimit-Remaining=-  Retry-After=10
requisição 4: HTTP 429  X-RateLimit-Remaining=-  Retry-After=10
requisição 5: HTTP 429  X-RateLimit-Remaining=-  Retry-After=10
requisição 6: HTTP 429  X-RateLimit-Remaining=-  Retry-After=10
requisição 7: HTTP 429  X-RateLimit-Remaining=-  Retry-After=10

### Corpo da resposta 429
HTTP 429
X-Correlation-ID: e94f40ab-d475-4a80-886b-f46c35717d93
{
  "type": "https://loja-aurora.example/erros/limite-excedido",
  "title": "LIMITE_EXCEDIDO",
  "status": 429,
  "detail": "Limite de requisições do cliente excedido.",
  "codigo": "LIMITE_EXCEDIDO",
  "correlation_id": "e94f40ab-d475-4a80-886b-f46c35717d93"
}

### Consulta de outra conta com cabeçalhos externos ignorados -> 403
HTTP 403
X-Correlation-ID: 9a53c067-632e-4acb-81f4-0070f5929f10
{
  "type": "https://loja-aurora.example/erros/pedido-de-outro-cliente",
  "title": "Acesso negado",
  "status": 403,
  "detail": "A identidade autenticada não corresponde ao cliente do pedido.",
  "codigo": "PEDIDO_DE_OUTRO_CLIENTE",
  "correlation_id": "9a53c067-632e-4acb-81f4-0070f5929f10"
}

### 8. Correlação no log: linhas com correlation_id=demo-clique-duplo-01
[gateway.log] {"servico": "gateway", "evento": "encaminhado", "correlation_id": "demo-clique-duplo-01", "metodo": "POST", "caminho": "/v1/pedidos", "status": 201, "latencia_ms": 47.4}
[gateway.log] {"servico": "gateway", "evento": "encaminhado", "correlation_id": "demo-clique-duplo-01", "metodo": "POST", "caminho": "/v1/pedidos", "status": 200, "latencia_ms": 2.4}
[api.log] {"servico": "api-pedidos", "evento": "pedido_criado", "correlation_id": "demo-clique-duplo-01", "pedido_id": "PED-B637BA318C", "valor_total": "529.70"}
[api.log] {"servico": "api-pedidos", "evento": "http", "correlation_id": "demo-clique-duplo-01", "metodo": "POST", "caminho": "/v1/pedidos", "status": 201}
[api.log] {"servico": "api-pedidos", "evento": "pedido_repetido", "correlation_id": "demo-clique-duplo-01", "pedido_id": "PED-B637BA318C"}
[api.log] {"servico": "api-pedidos", "evento": "http", "correlation_id": "demo-clique-duplo-01", "metodo": "POST", "caminho": "/v1/pedidos", "status": 200}
```

## O que a evidência mostra

| Exigência do enunciado | Onde aparece |
| --- | --- |
| Contrato validado | Validação do OpenAPI e testes `test_*_cumpre_contrato` |
| Mesmo pedido para a mesma `Idempotency-Key` | Passos 3 e 4 da demonstração e teste dos 10 cliques concorrentes |
| Respostas `401`, `403`, `429` e `200` | Passos 1, 2, 7 e 4/5 |
| Correlação no log | Passo 8: o mesmo `correlation_id` aparece no log do gateway e da API |
