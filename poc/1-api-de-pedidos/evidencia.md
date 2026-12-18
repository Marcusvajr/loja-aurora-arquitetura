# Evidência · POC 1 · API de Pedidos

Execução em 18/12/2026 no Windows, com Python 3.13.17. Os trechos abaixo vêm de `python verificar.py` na raiz do [projeto na versão testada](https://github.com/Marcusvajr/loja-aurora-arquitetura/commit/c3a9a6caeb28f54acbf3937c5e0529fd681852e0). Os horários, identificadores e tempos de execução podem variar.

Os 20 testes passaram. A demonstração usa o gateway e a API em portas locais. Os testes de `502` e `504` simulam falhas no cliente HTTP do gateway. No teste de perda da resposta, a API grava o pedido em SQLite antes da falha. O reenvio devolve o mesmo pedido e o banco continua com um registro.

## O que a evidência mostra

| Exigência do enunciado | Onde aparece |
| --- | --- |
| Contrato validado | Validação do OpenAPI e testes `test_*_cumpre_contrato` |
| Mesmo pedido para a mesma `Idempotency-Key` | Passos 3 e 4 da demonstração e teste dos 10 cliques concorrentes |
| Respostas `401`, `403`, `429` e `200` | Passos 1, 2, 7 e 4/5 |
| Correlação no log | Passo 8: o mesmo `correlation_id` aparece no log do gateway e da API |
| Falha de comunicação e tempo esgotado | `test_gateway_distingue_falhas_da_api` verifica o status, o corpo de erro, o identificador de correlação e o contrato nas duas operações |
| Resposta perdida após a gravação | `test_reenvio_apos_perda_da_resposta_recupera_o_pedido` verifica a sequência `504` → `200` e confirma que existe apenas um pedido |

## Contrato OpenAPI

```text
$ python validar_contrato.py
openapi.yaml: válido (OpenAPI 3.1.0, 2 caminhos, 2 operações)
```

## Testes automatizados

```text
$ python -m pytest -v --no-header
============================= test session starts =============================
collecting ... collected 20 items

tests/test_api_pedidos.py::test_dominio_recusa_pedido_vazio PASSED       [  5%]
tests/test_api_pedidos.py::test_dominio_calcula_total PASSED             [ 10%]
tests/test_api_pedidos.py::test_criacao_cumpre_contrato PASSED           [ 15%]
tests/test_api_pedidos.py::test_erro_cumpre_contrato PASSED              [ 20%]
tests/test_api_pedidos.py::test_validador_de_contrato_detecta_campo_renomeado PASSED [ 25%]
tests/test_api_pedidos.py::test_mesma_chave_mesmo_pedido PASSED          [ 30%]
tests/test_api_pedidos.py::test_mesma_chave_corpo_diferente_409 PASSED   [ 35%]
tests/test_api_pedidos.py::test_sem_chave_400 PASSED                     [ 40%]
tests/test_api_pedidos.py::test_dez_cliques_concorrentes_geram_um_pedido PASSED [ 45%]
tests/test_api_pedidos.py::test_correlacao_propagada PASSED              [ 50%]
tests/test_api_pedidos.py::test_pedido_so_do_titular_ou_atendimento PASSED [ 55%]
tests/test_api_pedidos.py::test_tamanho_da_chave[curta] PASSED           [ 60%]
tests/test_api_pedidos.py::test_tamanho_da_chave[xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx] PASSED [ 65%]
tests/test_api_pedidos.py::test_entrada_respeita_esquema PASSED          [ 70%]
tests/test_api_pedidos.py::test_gateway_exige_token_escopo_e_limita_por_conta PASSED [ 75%]
tests/test_api_pedidos.py::test_gateway_distingue_falhas_da_api[prazo-504-POST] PASSED [ 80%]
tests/test_api_pedidos.py::test_gateway_distingue_falhas_da_api[prazo-504-GET] PASSED [ 85%]
tests/test_api_pedidos.py::test_gateway_distingue_falhas_da_api[conexao-502-POST] PASSED [ 90%]
tests/test_api_pedidos.py::test_gateway_distingue_falhas_da_api[conexao-502-GET] PASSED [ 95%]
tests/test_api_pedidos.py::test_reenvio_apos_perda_da_resposta_recupera_o_pedido PASSED [100%]

============================= 20 passed in 2.18s ==============================
```

## Demonstração

```text
$ python demo.py

### 1. Sem token -> 401
HTTP 401
X-Correlation-ID: 26153682-bd49-465a-b4f1-83f99367cfb6
{
  "type": "https://loja-aurora.example/erros/token-ausente",
  "title": "TOKEN_AUSENTE",
  "status": 401,
  "detail": "Envie Authorization: Bearer <token>.",
  "codigo": "TOKEN_AUSENTE",
  "correlation_id": "26153682-bd49-465a-b4f1-83f99367cfb6"
}

### 2. Token sem escopo pedidos:escrita -> 403
HTTP 403
X-Correlation-ID: 16792c52-b366-4791-bc8b-b58882cd110c
{
  "type": "https://loja-aurora.example/erros/escopo-insuficiente",
  "title": "ESCOPO_INSUFICIENTE",
  "status": 403,
  "detail": "O token não tem o escopo pedidos:escrita.",
  "codigo": "ESCOPO_INSUFICIENTE",
  "correlation_id": "16792c52-b366-4791-bc8b-b58882cd110c"
}

### 3. Primeiro clique em Finalizar compra (Idempotency-Key d08921d4-5eae-4fe2-a566-73cf3fcf7e20) -> 201
HTTP 201
X-Correlation-ID: demo-clique-duplo-01
Location: /v1/pedidos/PED-44E442C35C
{
  "id": "PED-44E442C35C",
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
  "criado_em": "2026-12-18T12:38:25.640275+00:00"
}

### 4. Segundo clique com a mesma Idempotency-Key -> 200 com o MESMO pedido
HTTP 200
X-Correlation-ID: demo-clique-duplo-01
Idempotent-Replayed: true
{
  "id": "PED-44E442C35C",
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
  "criado_em": "2026-12-18T12:38:25.640275+00:00"
}

Mesmo pedido nas duas respostas? True

### 5. Consulta do pedido com token de leitura -> 200
HTTP 200
X-Correlation-ID: 5ae01ee4-1918-4421-8bc6-2e69d7f3e39a
{
  "id": "PED-44E442C35C",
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
  "criado_em": "2026-12-18T12:38:25.640275+00:00"
}

### 6. Regra de domínio violada (quantidade 50) -> 422
HTTP 422
X-Correlation-ID: f2ec0467-74d4-4097-92a0-c870a0915fe6
{
  "type": "https://loja-aurora.example/erros/quantidade-invalida",
  "title": "Regra de pedido violada",
  "status": 422,
  "detail": "A quantidade do SKU LIQ-0001 deve ficar entre 1 e 10.",
  "codigo": "QUANTIDADE_INVALIDA",
  "correlation_id": "f2ec0467-74d4-4097-92a0-c870a0915fe6"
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
X-Correlation-ID: 00cbe5de-70e4-4f03-8605-5ff638f5f34b
{
  "type": "https://loja-aurora.example/erros/limite-excedido",
  "title": "LIMITE_EXCEDIDO",
  "status": 429,
  "detail": "Limite de requisições do cliente excedido.",
  "codigo": "LIMITE_EXCEDIDO",
  "correlation_id": "00cbe5de-70e4-4f03-8605-5ff638f5f34b"
}

### Consulta de outra conta com cabeçalhos externos ignorados -> 403
HTTP 403
X-Correlation-ID: bed8b276-36a1-4e99-b29f-0018745a8de8
{
  "type": "https://loja-aurora.example/erros/pedido-de-outro-cliente",
  "title": "Acesso negado",
  "status": 403,
  "detail": "A identidade autenticada não corresponde ao cliente do pedido.",
  "codigo": "PEDIDO_DE_OUTRO_CLIENTE",
  "correlation_id": "bed8b276-36a1-4e99-b29f-0018745a8de8"
}

### 8. Correlação no log: linhas com correlation_id=demo-clique-duplo-01
[gateway.log] {"servico": "gateway", "evento": "encaminhado", "correlation_id": "demo-clique-duplo-01", "metodo": "POST", "caminho": "/v1/pedidos", "status": 201, "latencia_ms": 27.1}
[gateway.log] {"servico": "gateway", "evento": "encaminhado", "correlation_id": "demo-clique-duplo-01", "metodo": "POST", "caminho": "/v1/pedidos", "status": 200, "latencia_ms": 2.1}
[api.log] {"servico": "api-pedidos", "evento": "pedido_criado", "correlation_id": "demo-clique-duplo-01", "pedido_id": "PED-44E442C35C", "valor_total": "529.70"}
[api.log] {"servico": "api-pedidos", "evento": "http", "correlation_id": "demo-clique-duplo-01", "metodo": "POST", "caminho": "/v1/pedidos", "status": 201}
[api.log] {"servico": "api-pedidos", "evento": "pedido_repetido", "correlation_id": "demo-clique-duplo-01", "pedido_id": "PED-44E442C35C"}
[api.log] {"servico": "api-pedidos", "evento": "http", "correlation_id": "demo-clique-duplo-01", "metodo": "POST", "caminho": "/v1/pedidos", "status": 200}
```
