# Evidência · POC 3 · Implantação (opção B)

Execução de 29/12/2026 em Linux com Python 3.12.16. O comando `python verificar.py` foi executado na raiz do [projeto na versão testada](https://github.com/Marcusvajr/loja-aurora-arquitetura/commit/f5d769279bb3f78d864534d819d350f5b4084941). Os trechos abaixo correspondem à POC 3. Os tempos e identificadores variam entre execuções.

Os 12 testes passaram. O Moto simulou os buckets e as filas. O executor local chamou a função e removeu da fila as mensagens processadas com sucesso. A foto de 1.600 × 1.200 gerou uma miniatura WebP de 256 × 192 pixels. O evento do arquivo corrompido chegou à DLQ após três recebimentos. Não houve implantação na AWS.

## O que a evidência mostra

| Exigência do enunciado (opção B) | Onde aparece |
| --- | --- |
| Função acionada por evento simulada pelo Moto | Passo 2: o upload no bucket gera o evento `ObjectCreated`, a fila entrega à função e a função grava a miniatura |
| Miniatura gerada | Passo 2: `frente.jpg-256.webp` com 256x192, mantendo a proporção 4:3 da foto original de 1600x1200 |
| Mensagem na DLQ | Passo 3: o arquivo corrompido falha nas 3 tentativas e o evento vai para `aurora-miniaturas-eventos-dlq`, sem bloquear a fila principal |

## Verificação da infraestrutura

O comando `cfn-lint -r sa-east-1 -t infra/template.yaml` foi executado na pasta da POC com o cfn-lint 1.64.0. Terminou com código 0 e sem diagnósticos. O [teste de configuração](tests/test_infra.py) verifica se a função consome a mesma fila que recebe as notificações do S3, se a visibilidade cobre o tempo de execução e se a DLQ monitorada é a de destino.

Em uma conferência adicional, o AWS SAM Translator 1.118.0 gerou localmente os modelos de CloudFormation para os valores `homologacao` e `producao`. A conversão usou uma URI S3 de exemplo em memória no lugar da pasta local do código. Ambos os modelos passaram pelo cfn-lint. Essa etapa não envia pacotes nem comprova permissões efetivas, entrega de alarmes ou desempenho.

Na [configuração de implantação](infra/template.yaml), a visibilidade é 180 s e o limite é de cinco recebimentos. No Moto, a visibilidade é zero e o limite é três para permitir a demonstração imediata.

## Testes automatizados

```text
$ python -m pytest -v --no-header
============================= test session starts ==============================
collecting ... collected 12 items

tests/test_funcao.py::test_miniatura_respeita_tamanho_e_proporcao PASSED [  8%]
tests/test_funcao.py::test_arquivo_invalido_levanta_erro PASSED          [ 16%]
tests/test_funcao.py::test_upload_gera_miniatura PASSED                  [ 25%]
tests/test_funcao.py::test_upload_fora_do_prefixo_nao_aciona PASSED      [ 33%]
tests/test_funcao.py::test_arquivo_corrompido_vai_para_dlq PASSED        [ 41%]
tests/test_funcao.py::test_lote_misto_preserva_sucessos_e_isola_erros PASSED [ 50%]
tests/test_funcao.py::test_json_invalido_vai_para_dlq PASSED             [ 58%]
tests/test_funcao.py::test_fotos_com_mesmo_nome_e_extensoes_distintas_nao_se_sobrescrevem PASSED [ 66%]
tests/test_funcao.py::test_reentrega_da_mesma_foto_mantem_uma_miniatura PASSED [ 75%]
tests/test_funcao.py::test_mensagem_direta_fora_da_origem_permitida_vai_para_dlq[aurora-catalogo-imagens-originais-banners/home.jpg] PASSED [ 83%]
tests/test_funcao.py::test_mensagem_direta_fora_da_origem_permitida_vai_para_dlq[aurora-catalogo-imagens-miniaturas-produtos/A/foto.jpg] PASSED [ 91%]
tests/test_infra.py::test_configuracao_da_fila_e_da_funcao PASSED        [100%]

============================== 12 passed in 5.10s ==============================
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
{"servico": "funcao-miniaturas", "evento": "miniatura_gerada", "origem": "s3://aurora-catalogo-imagens-originais/produtos/LIQ-0001/frente.jpg", "destino": "s3://aurora-catalogo-imagens-miniaturas/produtos/LIQ-0001/frente.jpg-256.webp", "bytes_original": 79677, "bytes_miniatura": 274}
miniatura gerada: s3://aurora-catalogo-imagens-miniaturas/produtos/LIQ-0001/frente.jpg-256.webp  formato=WEBP  dimensões=256x192  274 bytes

### 3. Upload de um arquivo corrompido -> 3 tentativas -> DLQ
{"servico": "funcao-miniaturas", "evento": "falha", "message_id": "88fdb0ce-d301-40ca-b089-3601ce66219f", "erro": "ImagemInvalida", "tentativa": "1"}
{"servico": "funcao-miniaturas", "evento": "falha", "message_id": "88fdb0ce-d301-40ca-b089-3601ce66219f", "erro": "ImagemInvalida", "tentativa": "2"}
{"servico": "funcao-miniaturas", "evento": "falha", "message_id": "88fdb0ce-d301-40ca-b089-3601ce66219f", "erro": "ImagemInvalida", "tentativa": "3"}
mensagens restantes na fila principal: 0
mensagens na DLQ: 1
  DLQ -> objeto s3://aurora-catalogo-imagens-originais/produtos/PAN-0420/frente.jpg (ObjectCreated:Put)
miniaturas no bucket: ['produtos/LIQ-0001/frente.jpg-256.webp']
```
