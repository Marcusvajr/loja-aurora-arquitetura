# Evidência · POC 1 · API de Pedidos

Execução local em 15/12/2026 (horário de Brasília), Windows e Python 3.13.17. Saídas capturadas com `python verificar.py` na raiz do projeto, no commit `34865f1`. Os identificadores, horários, tamanhos e tempos de execução podem variar.

Na primeira tentativa, o cliente HTTP tentou iniciar o proxy SOCKS da sessão sem o pacote `socksio`. Nesta rodada, o processo de teste foi executado sem `ALL_PROXY` e com `localhost` e `127.0.0.1` em `NO_PROXY`. O gateway e a API se comunicaram localmente.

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

============================= 15 passed in 2.50s ==============================
```

## Demonstração

```text
$ python demo.py

### 1. Sem token -> 401
HTTP 401
X-Correlation-ID: bbe57356-dc24-40e5-8a39-9d4b16ee6ab7
{
  "type": "https://loja-aurora.example/erros/token-ausente",
  "title": "TOKEN_AUSENTE",
  "status": 401,
  "detail": "Envie Authorization: Bearer <token>.",
  "codigo": "TOKEN_AUSENTE",
  "correlation_id": "bbe57356-dc24-40e5-8a39-9d4b16ee6ab7"
}

### 2. Token sem escopo pedidos:escrita -> 403
HTTP 403
X-Correlation-ID: 39cc50c8-a6ce-4333-a00d-00e5ebb4b1e1
{
  "type": "https://loja-aurora.example/erros/escopo-insuficiente",
  "title": "ESCOPO_INSUFICIENTE",
  "status": 403,
  "detail": "O token não tem o escopo pedidos:escrita.",
  "codigo": "ESCOPO_INSUFICIENTE",
  "correlation_id": "39cc50c8-a6ce-4333-a00d-00e5ebb4b1e1"
}

### 3. Primeiro clique em Finalizar compra (Idempotency-Key 8047c4d0-1e47-4723-9e2f-71b11ee70224) -> 201
HTTP 201
X-Correlation-ID: demo-clique-duplo-01
Location: /v1/pedidos/PED-430BA3EEB7
{
  "id": "PED-430BA3EEB7",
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
  "criado_em": "2026-12-15T13:34:29.881279+00:00"
}

### 4. Segundo clique com a mesma Idempotency-Key -> 200 com o MESMO pedido
HTTP 200
X-Correlation-ID: demo-clique-duplo-01
Idempotent-Replayed: true
{
  "id": "PED-430BA3EEB7",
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
  "criado_em": "2026-12-15T13:34:29.881279+00:00"
}

Mesmo pedido nas duas respostas? True

### 5. Consulta do pedido com token de leitura -> 200
HTTP 200
X-Correlation-ID: b7a1ffce-4813-4fd0-aac6-2810822ee00f
{
  "id": "PED-430BA3EEB7",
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
  "criado_em": "2026-12-15T13:34:29.881279+00:00"
}

### 6. Regra de domínio violada (quantidade 50) -> 422
HTTP 422
X-Correlation-ID: 979bae71-bbf3-4839-96c3-68011cba14bb
{
  "type": "https://loja-aurora.example/erros/quantidade-invalida",
  "title": "Regra de pedido violada",
  "status": 422,
  "detail": "A quantidade do SKU LIQ-0001 deve ficar entre 1 e 10.",
  "codigo": "QUANTIDADE_INVALIDA",
  "correlation_id": "979bae71-bbf3-4839-96c3-68011cba14bb"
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
X-Correlation-ID: 4669cc57-24f9-46c6-89e9-d0e9adde0900
{
  "type": "https://loja-aurora.example/erros/limite-excedido",
  "title": "LIMITE_EXCEDIDO",
  "status": 429,
  "detail": "Limite de requisições do cliente excedido.",
  "codigo": "LIMITE_EXCEDIDO",
  "correlation_id": "4669cc57-24f9-46c6-89e9-d0e9adde0900"
}

### Consulta de outra conta com cabeçalhos externos ignorados -> 403
HTTP 403
X-Correlation-ID: 4971fe5e-6f42-4e5b-81d3-9472632e4de4
{
  "type": "https://loja-aurora.example/erros/pedido-de-outro-cliente",
  "title": "Acesso negado",
  "status": 403,
  "detail": "A identidade autenticada não corresponde ao cliente do pedido.",
  "codigo": "PEDIDO_DE_OUTRO_CLIENTE",
  "correlation_id": "4971fe5e-6f42-4e5b-81d3-9472632e4de4"
}

### 8. Correlação no log: linhas com correlation_id=demo-clique-duplo-01
[gateway.log] {"servico": "gateway", "evento": "encaminhado", "correlation_id": "demo-clique-duplo-01", "metodo": "POST", "caminho": "/v1/pedidos", "status": 201, "latencia_ms": 29.1}
[gateway.log] {"servico": "gateway", "evento": "encaminhado", "correlation_id": "demo-clique-duplo-01", "metodo": "POST", "caminho": "/v1/pedidos", "status": 200, "latencia_ms": 2.5}
[api.log] {"servico": "api-pedidos", "evento": "pedido_criado", "correlation_id": "demo-clique-duplo-01", "pedido_id": "PED-430BA3EEB7", "valor_total": "529.70"}
[api.log] {"servico": "api-pedidos", "evento": "http", "correlation_id": "demo-clique-duplo-01", "metodo": "POST", "caminho": "/v1/pedidos", "status": 201}
[api.log] {"servico": "api-pedidos", "evento": "pedido_repetido", "correlation_id": "demo-clique-duplo-01", "pedido_id": "PED-430BA3EEB7"}
[api.log] {"servico": "api-pedidos", "evento": "http", "correlation_id": "demo-clique-duplo-01", "metodo": "POST", "caminho": "/v1/pedidos", "status": 200}
```

## O que a evidência mostra

| Exigência do enunciado | Onde aparece |
| --- | --- |
| Contrato validado | Validação do OpenAPI e testes `test_*_cumpre_contrato` |
| Mesmo pedido para a mesma `Idempotency-Key` | Passos 3 e 4 da demonstração e teste dos 10 cliques concorrentes |
| Respostas `401`, `403`, `429` e `200` | Passos 1, 2, 7 e 4/5 |
| Correlação no log | Passo 8: o mesmo `correlation_id` aparece no log do gateway e da API |
