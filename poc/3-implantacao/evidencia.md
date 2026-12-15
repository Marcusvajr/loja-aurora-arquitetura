# Evidência · POC 3 · Implantação (opção B)

Execução em 15/12/2026 com Python 3.13.18. Saídas copiadas do terminal, sem edição.

## 1. Testes automatizados

```text
$ python -m pytest -v -p no:warnings
============================= test session starts ==============================
platform linux -- Python 3.13.18, pytest-9.2.0, pluggy-1.7.0 -- /tmp/venv/pi/bin/python
collecting ... collected 5 items

tests/test_funcao.py::test_miniatura_respeita_tamanho_e_proporcao PASSED [ 20%]
tests/test_funcao.py::test_arquivo_invalido_levanta_erro PASSED          [ 40%]
tests/test_funcao.py::test_upload_gera_miniatura PASSED                  [ 60%]
tests/test_funcao.py::test_upload_fora_do_prefixo_nao_aciona PASSED      [ 80%]
tests/test_funcao.py::test_arquivo_corrompido_vai_para_dlq PASSED        [100%]

============================== 5 passed in 0.65s ===============================
```

## 2. Demonstração

```text
$ python demo.py
### 1. Recursos criados (infra/recursos.py, espelho do infra/template.yaml)
buckets: ['aurora-catalogo-imagens-originais', 'aurora-catalogo-imagens-miniaturas']
filas:   ['aurora-miniaturas-eventos-dlq', 'aurora-miniaturas-eventos']
redrive: {"deadLetterTargetArn": "arn:aws:sqs:sa-east-1:123456789012:aurora-miniaturas-eventos-dlq", "maxReceiveCount": 3}

### 2. Upload de uma foto de produto 1600x1200 -> evento S3 -> fila -> função
{"servico": "funcao-miniaturas", "evento": "evento_de_teste_ignorado"}
{"servico": "funcao-miniaturas", "evento": "miniatura_gerada", "origem": "s3://aurora-catalogo-imagens-originais/produtos/LIQ-0001/frente.jpg", "destino": "s3://aurora-catalogo-imagens-miniaturas/produtos/LIQ-0001/frente-256.webp", "bytes_original": 79677, "bytes_miniatura": 274}
miniatura gerada: s3://aurora-catalogo-imagens-miniaturas/produtos/LIQ-0001/frente-256.webp  formato=WEBP  dimensões=256x192  274 bytes

### 3. Upload de um arquivo corrompido -> 3 tentativas -> DLQ
{"servico": "funcao-miniaturas", "evento": "falha", "message_id": "8194d453-d96a-441a-81e2-ebb20d8fc74b", "erro": "arquivo não é uma imagem válida", "tentativa": "1"}
{"servico": "funcao-miniaturas", "evento": "falha", "message_id": "8194d453-d96a-441a-81e2-ebb20d8fc74b", "erro": "arquivo não é uma imagem válida", "tentativa": "2"}
{"servico": "funcao-miniaturas", "evento": "falha", "message_id": "8194d453-d96a-441a-81e2-ebb20d8fc74b", "erro": "arquivo não é uma imagem válida", "tentativa": "3"}
mensagens restantes na fila principal: 0
mensagens na DLQ: 1
  DLQ -> objeto s3://aurora-catalogo-imagens-originais/produtos/PAN-0420/frente.jpg (ObjectCreated:Put)
miniaturas no bucket: ['produtos/LIQ-0001/frente-256.webp']
```

## O que a evidência mostra

| Exigência do enunciado (opção B) | Onde aparece |
| --- | --- |
| Função acionada por evento simulada pelo Moto | Passo 2: o upload no bucket gera o evento `ObjectCreated`, a fila entrega à função e a função grava a miniatura |
| Miniatura gerada | Passo 2: `frente-256.webp` com 256x192, mantendo a proporção 4:3 da foto original de 1600x1200 |
| Mensagem na DLQ | Passo 3: o arquivo corrompido falha nas 3 tentativas e o evento vai para `aurora-miniaturas-eventos-dlq`, sem bloquear a fila principal |
