# Parte 2 · Estilo e estrutura

## 2.1 Forças que decidem o estilo

| Força | De onde vem | O que pede da estrutura |
| --- | --- | --- |
| Isolar a carga do catálogo da carga dos pedidos | I1, cenário C1 | Dados e acesso separados por capacidade, sem um banco disputado por todos |
| Três times trabalhando em paralelo | Cenário C4 | Fronteiras claras, com um dono por capacidade |
| Equipe pequena e sem time de infraestrutura | Restrição da Parte 1 | Poucas unidades de implantação no início |
| Regras que mudam com frequência (frete, formas de pagamento, transportadoras) | Cenário C4 | Pontos de extensão sem mexer no núcleo |
| Lotes grandes do fornecedor com rejeição rastreável | Importação do catálogo | Etapas de transformação explícitas |

## 2.2 Alternativas avaliadas

| Critério | Camadas horizontais | Microkernel | Monólito modular |
| --- | --- | --- | --- |
| C1 · pico sem disputa | Ruim: uma camada de dados única continua sendo disputada | Neutro: o núcleo concentra o acesso a dados | O cache e a réplica reduzem leituras. Só separar esquemas não isola CPU e disco |
| C2 · estoque consistente | A reserva pode usar uma transação local | O núcleo pode reservar em uma transação se mantiver o saldo sob seu controle | Estoque verifica o saldo e reserva na mesma transação |
| C4 · mudança em um módulo | Ruim: uma regra nova atravessa as camadas de todas as capacidades | Bom para variações previstas, ruim para mudanças no núcleo | Bom: a mudança fica dentro do módulo dono |
| Custo de operação | Uma implantação para a aplicação | Uma implantação, com controle de versões dos plugins | Uma implantação, com testes de fronteira entre módulos |
| Risco característico | Sumidouro, com camadas que só repassam chamadas | *Core creep*, com o núcleo crescendo a cada plugin | Módulos que leem dados internos uns dos outros |

**Escolha:** monólito modular como estilo inicial, com camadas dentro de cada módulo e microkernel apenas nos adaptadores de pagamento e de transportadora. A decisão completa está no [ADR-001](../adr/ADR-001-estilo-inicial.md).

Os três estilos não se excluem. O monólito modular organiza o sistema por capacidade. As camadas organizam o código dentro de cada módulo, como a [POC 1](../poc/1-api-de-pedidos/) mostra no módulo de Pedidos. O microkernel resolve um ponto específico, que é aceitar transportadoras e provedores de pagamento novos como plugins de um contrato estável.

Uma camada lógica separa responsabilidades no código. Uma camada física exige comunicação entre processos ou máquinas. Na POC 1, API, aplicação, domínio e persistência rodam no mesmo processo. O gateway roda em outro e pode falhar mesmo quando a regra do pedido está correta.

## 2.3 Diagrama de módulos

```mermaid
%%{init: {"flowchart": {"nodeSpacing": 20, "padding": 8}}}%%
flowchart TB
    accTitle: Módulos da aplicação inicial
    accDescr: O gateway encaminha os canais para os módulos. Pedidos coordena Estoque e Pagamentos e publica a confirmação para Fiscal, Entrega e Notificações. O Carrinho pede a cotação de frete a Entrega.
    canais["Canais de venda,<br/>atendimento e coletores"] --> gw["Gateway de API"]
    imp["Importação<br/>do catálogo"]
    subgraph core["Backend Aurora"]
        car["Carrinho"]
        ped["Pedidos<br/>orquestra o fechamento"]
        cat["Catálogo e busca"]
        est["Estoque"]
        pag["Pagamentos<br/>núcleo + plugins"]
        subgraph reacao["Reagem a PedidoConfirmado"]
            ent["Entrega<br/>núcleo + plugins"]
            fis["Nota fiscal"]
            noti["Notificações"]
        end
    end
    gw --> car
    gw --> cat
    gw --> ped
    gw -->|"movimentação do CD"| est
    imp --> cat
    car -->|"preço e saldo"| cat
    car -->|"cotar frete"| ent
    ped -->|"autorizar / estornar"| pag
    ped -->|"reservar / liberar"| est
    est -.->|"EstoqueAlterado"| cat
    ped -.->|"PedidoConfirmado"| reacao
    pag --> ext["Provedor de<br/>pagamento,<br/>transportadora<br/>e emissor fiscal"]
    ent --> ext
    fis --> ext
```

*Figura 1 — Módulos do backend da Loja Aurora no estilo inicial, em uma única implantação e com um esquema de banco por módulo. Fonte: projeto Loja Aurora.*

**Leitura textual da figura:** o gateway encaminha os canais de venda para Catálogo, Carrinho e Pedidos. O atendimento consulta Pedidos e os coletores registram movimentações em Estoque. Os oito módulos ficam numa única implantação, mas cada um tem seu próprio esquema no banco. As setas cheias são chamadas síncronas por interface interna: Pedidos reserva e libera estoque e autoriza e estorna pagamentos, e Carrinho consulta preço e disponibilidade no Catálogo e pede a cotação de frete a Entrega. As setas tracejadas são eventos internos: Pedidos avisa Nota fiscal, Notificações e Entrega quando o pedido é confirmado, e Estoque avisa o Catálogo quando o saldo muda. Pagamentos, Entrega e Nota fiscal são os únicos módulos que falam com sistemas externos. A importação do catálogo é um pipeline à parte que grava no módulo de Catálogo.

### Regras de fronteira

| Regra | Como é verificada |
| --- | --- |
| Um módulo só acessa outro pela interface pública (`<modulo>/api.py`), nunca pelas tabelas | Contrato de dependências no `import-linter`, executado na esteira; a esteira falha se a regra for violada |
| Cada módulo tem um esquema próprio no PostgreSQL e um usuário de banco que só enxerga esse esquema | Permissões do banco (`GRANT` por esquema) |
| Dentro do módulo, a dependência é `api` → `aplicacao` → `dominio`, e o domínio não importa framework | Contrato de camadas no `import-linter` |
| Cada módulo tem um time dono | Arquivo `CODEOWNERS` no repositório |

### Donos dos módulos

| Time | Módulos | Motivo do agrupamento |
| --- | --- | --- |
| Vitrine | Catálogo e busca, Carrinho, Importação | Carga de leitura alta e mudanças frequentes de experiência |
| Pedidos | Pedidos, Pagamentos | O fechamento e o pagamento mudam juntos |
| Operações | Estoque, Entrega, Nota fiscal, Notificações | Integração com o CD, a transportadora e o emissor fiscal |

## 2.4 Importação do catálogo do fornecedor como *pipes and filters*

Para desenhar a importação, considerei lotes de milhares de itens em CSV ou JSON, algumas vezes por semana. Se um item falhar, a operação precisa localizar a linha e a etapa para corrigir apenas o registro afetado. Cada etapa vira um filtro com entrada, saída e rejeição explícitas.

```mermaid
flowchart TB
    accTitle: Importação do catálogo do fornecedor
    accDescr: Seis filtros transformam o arquivo em itens do catálogo. Falhas identificam o arquivo, a etapa e, quando disponível, a linha.
    arq["CSV ou JSON do fornecedor"] --> f1["1. Ler e converter"]
    f1 --> f2["2. Validar campos, SKU, EAN e preço"]
    f2 --> f3["3. Normalizar unidades, categoria e texto"]
    f3 --> f4["4. Enriquecer com imagens e dimensões"]
    f4 --> f5["5. Deduplicar por EAN e SKU do fornecedor"]
    f5 --> f6["6. Publicar no Catálogo"]
    f1 -.->|"arquivo ilegível"| rej[("Registro de rejeições")]
    f2 -.-> rej
    f3 -.-> rej
    f4 -.-> rej
    f5 -.-> rej
    f6 -.->|"falha de gravação"| rej
```

*Figura 2 — Importação do catálogo como pipes and filters. Fonte: projeto Loja Aurora.*

**Leitura textual da figura:** o primeiro filtro converte o arquivo em registros. Os próximos quatro validam, normalizam, enriquecem e eliminam duplicatas. O último publica os itens aceitos. Cada rejeição informa arquivo, etapa e motivo. Se houver uma linha identificável, a operação pode corrigir e reenviar apenas o item afetado.

| Filtro | Tipo canônico | Entrada | Saída | Rejeição |
| --- | --- | --- | --- | --- |
| Ler e converter | Produtor (*source*) | Arquivo | Registro padrão | Arquivo ilegível |
| Validar | Testador | Registro | Registro válido | Campo ausente ou inválido |
| Normalizar | Transformador | Registro válido | Registro normalizado | Categoria sem correspondência |
| Enriquecer | Transformador | Registro normalizado | Registro com imagens e dimensões | Imagem inacessível |
| Deduplicar | Testador | Registro enriquecido | Registro único | Duplicado |
| Publicar | Consumidor (*sink*) | Registro único | Item no catálogo | Falha de gravação |

**Por que este estilo aqui:** um fornecedor novo com outro formato só exige um novo conversor no primeiro filtro, e uma regra de validação nova só muda o segundo filtro. As fotos publicadas no filtro 6 disparam a geração de miniaturas da [POC 3](../poc/3-implantacao/).

**Limite do estilo:** os filtros não compartilham estado. A deduplicação usa uma consulta ao catálogo e não uma variável global, para não criar o anti-padrão de estado compartilhado invisível.

## 2.5 Consequências

- O primeiro passo da migração é organizar o código atual nesses oito módulos e separar os esquemas, ainda numa implantação só. Esquemas separam permissões, mas ainda disputam CPU e disco. Para reduzir a contenção de I1, a proposta direciona leituras do Catálogo para cache e réplica e compara o p95 antes e depois.
- A separação física de alguns módulos em serviços é decidida na [Parte 4](4-servicos-e-dados.md), com base nos incidentes e nas metas dos cenários. O [ADR-003](../adr/ADR-003-decomposicao-em-servicos.md) substitui o ADR-001 nessa parte.

## Referências

- Material da disciplina, Módulo 1: padrões e decisões, caso real Prime Video.
- RICHARDS, Mark; FORD, Neal. *Fundamentals of Software Architecture*. O'Reilly, 2020.

## Decisão registrada

[ADR-001 — Estilo inicial](../adr/ADR-001-estilo-inicial.md) · [Caso Prime Video no material da disciplina](https://marco-mendes.github.io/arquitetura-software/modulo-1-visao-geral/casos-reais/)
