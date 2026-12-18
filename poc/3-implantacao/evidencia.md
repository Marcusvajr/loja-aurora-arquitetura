# Evidência · POC 3 · Implantação (opção B)

Execução em 18/12/2026 no Windows, com Python 3.13.17. Os trechos abaixo vêm de `python verificar.py` na raiz do [projeto na versão testada](https://github.com/Marcusvajr/loja-aurora-arquitetura/commit/c3a9a6caeb28f54acbf3937c5e0529fd681852e0). Os horários, identificadores e tempos de execução podem variar.

Os 7 testes passaram. A simulação com Moto gerou uma miniatura de 256 × 192 pixels e enviou o evento do arquivo corrompido para a DLQ depois de três tentativas. A execução foi local, sem implantação na AWS.

## O que a evidência mostra

| Exigência do enunciado (opção B) | Onde aparece |
| --- | --- |
| Função acionada por evento simulada pelo Moto | Passo 2: o upload no bucket gera o evento `ObjectCreated`, a fila entrega à função e a função grava a miniatura |
| Miniatura gerada | Passo 2: `frente-256.webp` com 256x192, mantendo a proporção 4:3 da foto original de 1600x1200 |
| Mensagem na DLQ | Passo 3: o arquivo corrompido falha nas 3 tentativas e o evento vai para `aurora-miniaturas-eventos-dlq`, sem bloquear a fila principal |

## Testes automatizados

```text
$ python -m pytest -v --no-header
============================= test session starts =============================
collecting ... collected 7 items

tests/test_funcao.py::test_miniatura_respeita_tamanho_e_proporcao PASSED [ 14%]
tests/test_funcao.py::test_arquivo_invalido_levanta_erro PASSED          [ 28%]
tests/test_funcao.py::test_upload_gera_miniatura PASSED                  [ 42%]
tests/test_funcao.py::test_upload_fora_do_prefixo_nao_aciona PASSED      [ 57%]
tests/test_funcao.py::test_arquivo_corrompido_vai_para_dlq PASSED        [ 71%]
tests/test_funcao.py::test_lote_misto_preserva_sucessos_e_isola_erros PASSED [ 85%]
tests/test_funcao.py::test_json_invalido_vai_para_dlq PASSED             [100%]

============================== 7 passed in 3.57s ==============================
```

## Demonstração

```text
$ python demo.py
### 1. Recursos criados (infra/recursos.py, simulação de buckets e filas)
buckets: ['aurora-catalogo-imagens-originais', 'aurora-catalogo-imagens-miniaturas']
filas:   ['aurora-miniaturas-eventos-dlq', 'aurora-miniaturas-eventos']
redrive: {"deadLetterTargetArn": "arn:aws:sqs:sa-east-1:123456789012:aurora-miniaturas-eventos-dlq", "maxReceiveCount": 3}

### 2. Upload de uma foto de produto 1600x1200 -> evento S3 -> fila -> função
{"servico": "funcao-miniaturas", "evento": "evento_de_teste_ignorado"}
{"servico": "funcao-miniaturas", "evento": "miniatura_gerada", "origem": "s3://aurora-catalogo-imagens-originais/produtos/LIQ-0001/frente.jpg", "destino": "s3://aurora-catalogo-imagens-miniaturas/produtos/LIQ-0001/frente-256.webp", "bytes_original": 79677, "bytes_miniatura": 274}
miniatura gerada: s3://aurora-catalogo-imagens-miniaturas/produtos/LIQ-0001/frente-256.webp  formato=WEBP  dimensões=256x192  274 bytes

### 3. Upload de um arquivo corrompido -> 3 tentativas -> DLQ
{"servico": "funcao-miniaturas", "evento": "falha", "message_id": "b40accc8-83a3-4ba4-846f-7803e29df5e8", "erro": "ImagemInvalida", "tentativa": "1"}
{"servico": "funcao-miniaturas", "evento": "falha", "message_id": "b40accc8-83a3-4ba4-846f-7803e29df5e8", "erro": "ImagemInvalida", "tentativa": "2"}
{"servico": "funcao-miniaturas", "evento": "falha", "message_id": "b40accc8-83a3-4ba4-846f-7803e29df5e8", "erro": "ImagemInvalida", "tentativa": "3"}
mensagens restantes na fila principal: 0
mensagens na DLQ: 1
  DLQ -> objeto s3://aurora-catalogo-imagens-originais/produtos/PAN-0420/frente.jpg (ObjectCreated:Put)
miniaturas no bucket: ['produtos/LIQ-0001/frente-256.webp']
```
