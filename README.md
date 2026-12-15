# Loja Aurora · Arquitetura do backend

Projeto integrador da disciplina **Arquitetura de Back End** da PUC Minas. [Enunciado e critérios do professor Marco Mendes](https://marco-mendes.github.io/arquitetura-software/projeto-integrador/).

O problema da Loja Aurora aparece em situações como o clique duplo que gerou duas autorizações de pagamento e a indisponibilidade da transportadora que parou vendas por 40 minutos. A proposta trata esses incidentes em três momentos. Primeiro, registrar a intenção de compra uma única vez. Depois, reservar estoque e autorizar o pagamento. Por fim, processar nota fiscal, entrega e notificações por filas independentes.

## Resumo da arquitetura

- **Estilo:** começa como monólito modular ([ADR-001](adr/ADR-001-estilo-inicial.md)) e evolui para cinco serviços com banco próprio: Vitrine, Pedidos, Estoque, Pagamentos e Pós-venda ([ADR-003](adr/ADR-003-decomposicao-em-servicos.md)).
- **APIs:** REST com contrato OpenAPI, evolução só aditiva e `Idempotency-Key` ([ADR-002](adr/ADR-002-estilo-de-api.md)).
- **Fechamento de pedido:** SAGA orquestrada, com prazo, nova tentativa e disjuntor nas chamadas síncronas.
- **Governança:** identidade, escopo, limite de tráfego e correlação no gateway declarativo; implantação só pela esteira ([ADR-004](adr/ADR-004-politicas-no-gateway.md)).
- **Eventos:** SNS + SQS, com *outbox*, *inbox* e DLQ ([ADR-005](adr/ADR-005-mensageria.md)).
- **Nuvem:** AWS, ECS com Fargate, Lambda e serviços gerenciados, numa região com três zonas ([ADR-006](adr/ADR-006-modelo-de-execucao.md)).

## Como ler as decisões

A [Parte 1](docs/1-contexto-e-qualidade.md) identifica os incidentes de I1 a I6 e os cenários de C1 a C7. A organização modular da Parte 2 é o primeiro passo de migração. A Parte 4 apresenta a arquitetura de destino. O ADR-003 substitui a implantação única do ADR-001 e preserva as fronteiras internas. Cada registro segue o [modelo da disciplina](https://marco-mendes.github.io/arquitetura-software/referencia/template-adr/) e indica quando rever a escolha.

## Documento de arquitetura

| Parte | Arquivo | Artefatos |
| --- | --- | --- |
| 1 · Contexto e qualidade | [docs/1-contexto-e-qualidade.md](docs/1-contexto-e-qualidade.md) | Diagrama de contexto e cenários de qualidade |
| 2 · Estilo e estrutura | [docs/2-estilo-e-estrutura.md](docs/2-estilo-e-estrutura.md) | Diagrama de módulos e importação do catálogo como *pipes and filters* |
| 3 · APIs e integrações | [docs/3-apis-e-integracoes.md](docs/3-apis-e-integracoes.md) | [openapi.yaml](docs/openapi.yaml), mapa de erros e adaptadores |
| 4 · Serviços e dados | [docs/4-servicos-e-dados.md](docs/4-servicos-e-dados.md) | Diagrama de contêineres, dono dos dados e SAGA |
| 5 · Governança | [docs/5-governanca.md](docs/5-governanca.md) | Políticas, gateway, BFF, observabilidade e SLO |
| 6 · Eventos | [docs/6-eventos.md](docs/6-eventos.md) | [pedido-confirmado.yaml](docs/pedido-confirmado.yaml), *outbox*, *inbox* e DLQ |
| 7 · Nuvem e implantação | [docs/7-nuvem-e-implantacao.md](docs/7-nuvem-e-implantacao.md) | Diagrama de implantação, capacidade, esteira e seis Rs |

## Decisões (ADRs)

| ADR | Decisão | Caso real | Estado |
| --- | --- | --- | --- |
| [ADR-001](adr/ADR-001-estilo-inicial.md) | Monólito modular como estilo inicial | Prime Video | Substituída pelo ADR-003 na parte de implantação |
| [ADR-002](adr/ADR-002-estilo-de-api.md) | REST com OpenAPI, evolução aditiva e `Idempotency-Key` | API do Twitter | Aceita |
| [ADR-003](adr/ADR-003-decomposicao-em-servicos.md) | Cinco serviços com banco próprio e SAGA orquestrada | Netflix | Aceita |
| [ADR-004](adr/ADR-004-politicas-no-gateway.md) | Políticas no gateway declarativo e implantação só pela esteira | Knight Capital | Aceita |
| [ADR-005](adr/ADR-005-mensageria.md) | SNS + SQS com *outbox* e *inbox* | LinkedIn | Aceita |
| [ADR-006](adr/ADR-006-modelo-de-execucao.md) | ECS com Fargate, Lambda e serviços gerenciados | iFood | Aceita |

## Provas de conceito

Validadas com Python 3.13.17 no Windows, sem Docker e sem conta na AWS. Cada pasta tem um `README.md` com os comandos e um `evidencia.md` com a saída copiada do terminal.

| POC | O que mostra | Pasta |
| --- | --- | --- |
| 1 · API de Pedidos | API em camadas atrás de um gateway; contrato validado; mesma `Idempotency-Key` gera o mesmo pedido; respostas `401`, `403`, `429` e `200`; correlação no log | [poc/1-api-de-pedidos](poc/1-api-de-pedidos/) |
| 2 · Fechamento de pedido | SAGA com pagamento recusado e estoque liberado, disjuntor aberto, compensação em `requer_intervencao`, mensagem repetida com uma só nota fiscal e mensagem inválida na DLQ | [poc/2-fechamento-de-pedido](poc/2-fechamento-de-pedido/) |
| 3 · Implantação (opção B) | Função acionada por evento simulada pelo Moto, com miniatura gerada e mensagem na DLQ | [poc/3-implantacao](poc/3-implantacao/) |

### Como reproduzir a revisão

Na raiz do repositório, em PowerShell com Python 3.13, deixe as portas 8000 e 8001 livres. Os comandos usam o interpretador do ambiente virtual diretamente.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r poc/1-api-de-pedidos/requirements.txt -r poc/2-fechamento-de-pedido/requirements.txt -r poc/3-implantacao/requirements.txt
.\.venv\Scripts\python.exe verificar.py
```

Em Linux ou macOS, use `python3 -m venv .venv` e substitua o caminho do executável por `.venv/bin/python`. O [verificador](verificar.py) roda cada suíte em processo próprio, executa as demonstrações e termina com o [ensaio integrado](fluxo_integrado.py). Qualquer falha de comando interrompe a sequência.

| Evidência | Resultado da execução local | Limite |
| --- | --- | --- |
| [API e gateway](poc/1-api-de-pedidos/evidencia.md) | 15 testes. Dez chamadas concorrentes na API criaram um único pedido | Gateway em Python, JWT local e SQLite em memória |
| [Fechamento e ensaio integrado](poc/2-fechamento-de-pedido/evidencia.md) | 16 testes. No ensaio adicional, dois cliques e duas publicações resultaram em uma autorização, uma nota e um aviso | Adaptador local entre POCs, estoque e pagamentos simulados, SNS e SQS padrão no Moto |
| [Miniaturas](poc/3-implantacao/evidencia.md) | 7 testes. Uma foto de 1.600 × 1.200 gerou WebP de 256 × 192. O arquivo corrompido foi para a DLQ | Handler chamado localmente com S3 e SQS no Moto |

Os 38 testes verificam comportamento. As propostas de infraestrutura, prazos, capacidade, SLOs e custo dependem de validação em ambiente representativo. A POC 3 segue a opção B. Não houve implantação na AWS.

## Uso de inteligência artificial

Na primeira versão, o Claude (Anthropic) apoiou a organização dos materiais e a elaboração dos textos, diagramas, contratos, código e testes. Na revisão, o ChatGPT com Codex (OpenAI) comparou os arquivos com o enunciado, revisou os textos e as decisões, corrigiu implementações, acrescentou testes e executou as demonstrações. As evidências registram execuções locais com dados fictícios. Esta versão está em revisão pelo estudante, que deverá conferir os resultados, avaliar as hipóteses e validar as decisões antes da entrega.
