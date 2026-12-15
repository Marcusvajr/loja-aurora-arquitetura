# Loja Aurora · Arquitetura do backend

Trabalho final da disciplina **Arquitetura de Back End** (pós-graduação em Arquitetura de Software Distribuído, PUC Minas, prof. Marco Mendes).

O repositório propõe a nova arquitetura do backend da Loja Aurora, uma loja online que hoje usa uma aplicação única para o site, o aplicativo e um marketplace parceiro. A proposta parte dos seis incidentes do último ano e tem três partes: um documento de arquitetura em sete partes, seis ADRs e três provas de conceito.

## Resumo da arquitetura

- **Estilo:** começa como monólito modular ([ADR-001](adr/ADR-001-estilo-inicial.md)) e evolui para cinco serviços com banco próprio: Vitrine, Pedidos, Estoque, Pagamentos e Pós-venda ([ADR-003](adr/ADR-003-decomposicao-em-servicos.md)).
- **APIs:** REST com contrato OpenAPI, evolução só aditiva e `Idempotency-Key` ([ADR-002](adr/ADR-002-estilo-de-api.md)).
- **Fechamento de pedido:** SAGA orquestrada, com prazo, nova tentativa e disjuntor nas chamadas síncronas.
- **Governança:** identidade, escopo, limite de tráfego e correlação no gateway declarativo; implantação só pela esteira ([ADR-004](adr/ADR-004-politicas-no-gateway.md)).
- **Eventos:** SNS + SQS, com *outbox*, *inbox* e DLQ ([ADR-005](adr/ADR-005-mensageria.md)).
- **Nuvem:** AWS, ECS com Fargate, Lambda e serviços gerenciados, numa região com três zonas ([ADR-006](adr/ADR-006-modelo-de-execucao.md)).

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

Todas em Python 3.11 ou mais recente, sem Docker e sem conta na AWS. Cada pasta tem um `README.md` com os comandos e um `evidencia.md` com a saída copiada do terminal.

| POC | O que mostra | Pasta |
| --- | --- | --- |
| 1 · API de Pedidos | API em camadas atrás de um gateway; contrato validado; mesma `Idempotency-Key` gera o mesmo pedido; respostas `401`, `403`, `429` e `200`; correlação no log | [poc/1-api-de-pedidos](poc/1-api-de-pedidos/) |
| 2 · Fechamento de pedido | SAGA com pagamento recusado e estoque liberado, disjuntor aberto, compensação em `requer_intervencao`, mensagem repetida com uma só nota fiscal e mensagem inválida na DLQ | [poc/2-fechamento-de-pedido](poc/2-fechamento-de-pedido/) |
| 3 · Implantação (opção B) | Função acionada por evento simulada pelo Moto, com miniatura gerada e mensagem na DLQ | [poc/3-implantacao](poc/3-implantacao/) |

Para rodar todas as POCs de uma vez:

```bash
cd poc/1-api-de-pedidos && python -m venv .venv && . .venv/bin/activate && pip install -r requirements.txt && python -m pytest && python demo.py
```

No Windows (PowerShell), troque `. .venv/bin/activate` por `.venv\Scripts\Activate.ps1`. Repita nas pastas das POCs 2 e 3.

## Suposições

Os números que não vêm do enunciado (por exemplo, visualizações por pedido, acerto da CDN e vazão por tarefa) estão marcados como **suposição** no texto e precisam ser confirmados com medição.

## Uso de inteligência artificial

Este trabalho usou o assistente de IA Claude (Anthropic) como apoio: leitura e organização do material da disciplina, rascunho dos textos e diagramas, escrita e execução do código e dos testes das POCs e revisão de consistência. As saídas registradas nos arquivos `evidencia.md` vieram de execuções reais dos programas. As decisões foram revisadas e validadas pelo autor, que é responsável pelo conteúdo entregue.
