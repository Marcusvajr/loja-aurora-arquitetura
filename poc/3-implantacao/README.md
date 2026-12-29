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
    fn -->|"foto.jpg-256.webp"| mini[("S3 · miniaturas")]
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
├── tests/
│   ├── test_funcao.py      miniatura, reentrega, lote misto e DLQ
│   └── test_infra.py       conferência das ligações no template SAM
├── demo.py                 upload válido e upload corrompido
└── evidencia.md            saída das execuções
```

## Como executar

Use Python 3.12 ou 3.13. A revisão mais recente usou a versão 3.12, como no SAM. Execute nesta pasta. No PowerShell, use os comandos abaixo. No Linux ou macOS, troque a linha de ativação por `source .venv/bin/activate`.

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python -m pytest -v --no-header
python demo.py
```

O [executor local](funcao/executor_local.py) lê as mensagens e chama a função diretamente. O Moto simula o S3 e o SQS. A simulação não cria uma Lambda nem testa permissões na AWS.

## Diferenças entre a demonstração e o SAM

| Configuração | Execução local | Proposta de implantação |
| --- | --- | --- |
| Fila de origem | Visibilidade de 0 s para repetir sem espera | 180 s para uma função com prazo de 30 s e sem janela de agregação |
| Envio para a DLQ | Após 3 recebimentos sem sucesso | Após 5 recebimentos sem sucesso, com retenção de 14 dias na DLQ |
| Lote | Até 10 mensagens pelo executor | Até 10 pelo mapeamento SQS da Lambda |
| Concorrência | Um executor | Até 20 chamadas simultâneas pela fila e 20 reservadas para a função |
| Alarme | A demonstração lê a DLQ | O CloudWatch entra em alarme se encontrar mensagem visível. O canal de aviso precisa ser conectado em homologação |

Os três recebimentos do diagrama se referem à demonstração. O [template SAM](infra/template.yaml) segue as [recomendações da AWS para filas SQS](https://docs.aws.amazon.com/lambda/latest/dg/services-sqs-configure.html). O limite de concorrência controla o ritmo de processamento, mas não fixa o custo mensal. Uma fila crescente exige acompanhar também a idade da mensagem mais antiga.

O [teste de infraestrutura](tests/test_infra.py) confere as referências entre recursos e os limites de execução. Para verificar o esquema do SAM com o [cfn-lint](https://github.com/aws-cloudformation/cfn-lint) instalado, execute `cfn-lint -r sa-east-1 -t infra/template.yaml` nesta pasta. A validação é local. A [Parte 7](../../docs/7-nuvem-e-implantacao.md) descreve a publicação e a reversão da versão.

## Decisões da POC

- A fila absorve o lote de fotos e separa as falhas para análise. Uma notificação `s3:TestEvent` apenas confirma a configuração do S3 e é ignorada.
- O filtro do S3 seleciona `produtos/`. A função também confere o bucket de origem e o prefixo, inclusive quando a mensagem chega diretamente à fila. A política do SAM permite ler originais e gravar miniaturas apenas nesse prefixo dos respectivos buckets.
- A miniatura inclui a extensão do original. Assim, `frente.jpg` e `frente.png` geram `frente.jpg-256.webp` e `frente.png-256.webp`. O catálogo deve apontar para a nova chave. Antes de remover imagens no formato anterior, é preciso regerar as miniaturas e atualizar as referências.
- Com `ReportBatchItemFailures`, a unidade de repetição é a **mensagem SQS**. Se ela contiver várias fotos e uma falhar, toda a mensagem poderá voltar. Reprocessar a mesma chave regrava a miniatura no mesmo destino. Isso evita outra chave, mas pode repetir trabalho. A proposta pressupõe uma chave nova para cada revisão da foto, sem garantia de ordem entre substituições simultâneas do mesmo objeto.
- Os nomes dos buckets e o tamanho vêm de `BUCKET_ORIGINAIS`, `BUCKET_MINIATURAS` e `MINIATURA_TAMANHO`. Os valores padrão servem à simulação.

## Origem do código

O código foi escrito para a Loja Aurora. O uso do Moto para simular S3 e SQS segue o que as ODAs 11 e 12 do material da disciplina demonstram (Marco Mendes, [odas-arquitetura-software](https://github.com/aulas-marco/odas-arquitetura-software)). Nenhum arquivo foi copiado das ODAs.
