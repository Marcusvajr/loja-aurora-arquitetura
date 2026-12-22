# POC 3 · Implantação (opção B: função acionada por evento)

Função que gera a miniatura de cada foto de produto enviada ao catálogo. O upload no bucket de originais gera um evento, o evento vai para uma fila SQS com DLQ, e a função lê a fila, gera a miniatura em WebP e grava no bucket de miniaturas. S3 e SQS são simulados pelo Moto, sem conta na AWS.

Escolhi a opção B porque ela exercita o modelo de execução que o [ADR-006](../../adr/ADR-006-modelo-de-execucao.md) adota para tarefas assíncronas e irregulares do catálogo, e porque roda em qualquer computador sem Docker nem Kubernetes. A implantação em contêiner dos serviços síncronos (opção A) está descrita na [Parte 7](../../docs/7-nuvem-e-implantacao.md), como alternativa conceitual, sem manifestos executados.

## Por que miniaturas no caso da Loja Aurora

Como hipótese de dimensionamento, a importação do catálogo do fornecedor (Parte 2) traz lotes de milhares de fotos de uma vez, poucas vezes por semana. A página de produto precisa de imagens pequenas para cumprir o cenário C1 (p95 de 300 ms). Uma função paga só pelo processamento, escala sozinha durante o lote e fica parada no resto do tempo, o que pode reduzir o custo em relação a um contêiner sempre ligado, dependendo do volume.

## Fluxo

```mermaid
flowchart TB
    accTitle: Geração de miniaturas por evento
    accDescr: A fila recebe criações no prefixo produtos. A função informa quais mensagens falharam. O lote mantém os sucessos e a DLQ recebe as mensagens que esgotam as tentativas.
    imp["Importação do catálogo"] -->|"produtos/SKU/foto.jpg"| orig[("S3 · originais")]
    orig -->|"ObjectCreated"| fila["SQS · eventos"]
    fila -->|"até 10 mensagens"| fn["Função de miniaturas"]
    fn -->|"foto-256.webp"| mini[("S3 · miniaturas")]
    fn -.->|"identificadores com falha"| fila
    fila -->|"3 recebimentos sem sucesso"| dlq["DLQ"]
    dlq -.->|"mensagem visível"| alarme["Alarme previsto no SAM"]
```

**Texto alternativo:** a criação de uma foto em `produtos/` envia um evento para a fila. A função grava as miniaturas em outro bucket. Em um lote misto, somente mensagens com falha voltam para processamento. Após três recebimentos sem sucesso, a fila encaminha a mensagem para a DLQ. O alarme está definido no template SAM e não foi acionado na AWS.

*Figura 1 — Fluxo da POC 3. Fonte: projeto Loja Aurora.*

## Estrutura

```text
3-implantacao/
├── funcao/
│   ├── handler.py          a função: handler(event, context) no formato Lambda com origem SQS
│   └── executor_local.py   faz o papel do mapeamento SQS -> Lambda na execução local
├── infra/
│   ├── template.yaml       infraestrutura como código (AWS SAM): buckets, fila, DLQ, função, alarme
│   └── recursos.py         simula buckets, notificações e filas
├── tests/test_funcao.py    testes de miniatura, lote misto e DLQ
├── demo.py                 upload válido e upload corrompido
└── evidencia.md            saída das execuções
```

## Como executar

Use Python 3.13, versão usada na validação. Execute nesta pasta. No PowerShell, use os comandos abaixo. No Linux ou macOS, troque a linha de ativação por `source .venv/bin/activate`.

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python -m pytest -v --no-header
python demo.py
```

O teste usa o Moto para S3 e SQS e chama o handler em Python. A implantação na AWS, o IAM e o alarme ficam fora da simulação. O [template SAM](infra/template.yaml) usa o código de `funcao/` com dependências próprias. Para verificar o arquivo sem criar recursos, use `cfn-lint -r sa-east-1 -t infra/template.yaml` com o cfn-lint instalado.

## Decisões da POC

- **Fila entre o S3 e a função.** O S3 poderia chamar a função direto, mas a fila dá nova tentativa controlada, DLQ e absorve o pico de um lote grande sem perder eventos.
- **`ReportBatchItemFailures`.** Quando uma foto do lote falha, só ela volta para a fila. Cada mensagem bem-sucedida é removida. Uma mensagem pode conter vários registros do S3. Nesse caso, a repetição sobrescreve a mesma chave de destino.
- **Evento de teste ignorado.** O S3 envia um `s3:TestEvent` ao configurar a notificação. A função o reconhece e não o trata como erro.
- **Concorrência reservada de 20** no template, para que um lote enorme não estoure o custo nem a cota da conta.
- **Configuração por variável de ambiente** (`BUCKET_MINIATURAS`, `MINIATURA_TAMANHO`), conforme o fator III dos doze fatores.

## Origem do código

O código foi escrito para a Loja Aurora. O uso do Moto para simular S3 e SQS segue o que as ODAs 11 e 12 do material da disciplina demonstram (Marco Mendes, [odas-arquitetura-software](https://github.com/aulas-marco/odas-arquitetura-software)). Nenhum arquivo foi copiado das ODAs.
