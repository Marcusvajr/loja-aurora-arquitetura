# Parte 2 · Estilo e estrutura

Esta parte escolhe o estilo inicial do backend, desenha os módulos e define a importação do catálogo do fornecedor como *pipes and filters*. A régua são os cenários da [Parte 1](1-contexto-e-qualidade.md), principalmente C1 (pico), C2 (estoque) e C4 (modificabilidade).

## 2.1 Forças que decidem o estilo

| Força | De onde vem | O que pede da estrutura |
| --- | --- | --- |
| Isolar a carga do catálogo da carga dos pedidos | I1, cenário C1 | Dados e acesso separados por capacidade, sem um banco disputado por todos |
| Três times trabalhando em paralelo | Cenário C4 | Fronteiras claras, com um dono por capacidade |
| Equipe pequena e sem time de infraestrutura | Restrição da Parte 1 | Poucas unidades de implantação no início |
| Regras que mudam com frequência (frete, formas de pagamento, transportadoras) | Cenário C4 | Pontos de extensão sem mexer no núcleo |
| Lotes grandes do fornecedor com rejeição rastreável | Importação do catálogo | Etapas de transformação explícitas |

## 2.2 Alternativas avaliadas

| Critério | Camadas (como hoje) | Microkernel | Monólito modular |
| --- | --- | --- | --- |
| C1 · pico sem disputa | Ruim: uma camada de dados única continua sendo disputada | Neutro: o núcleo concentra o acesso a dados | Bom: cada módulo tem esquema próprio e pode ganhar réplica de leitura ou sair depois |
| C2 · estoque consistente | Bom: transação local | Bom | Bom: a reserva é uma transação local no módulo de Estoque |
| C4 · mudança em um módulo | Ruim: uma regra nova atravessa as camadas de todas as capacidades | Bom para variações previstas, ruim para mudanças no núcleo | Bom: a mudança fica dentro do módulo dono |
| Custo de operação | Baixo | Baixo | Baixo: continua sendo uma implantação |
| Risco característico | Sumidouro, com camadas que só repassam chamadas | *Core creep*, com o núcleo crescendo a cada plugin | Módulos que leem dados internos uns dos outros |

**Escolha:** monólito modular como estilo inicial, com camadas dentro de cada módulo e microkernel apenas nos adaptadores de pagamento e de transportadora. A decisão completa está no [ADR-001](../adr/ADR-001-estilo-inicial.md).

Os três estilos não se excluem. O monólito modular organiza o sistema por capacidade. As camadas organizam o código dentro de cada módulo, como a [POC 1](../poc/1-api-de-pedidos/) mostra no módulo de Pedidos. O microkernel resolve um ponto específico, que é aceitar transportadoras e provedores de pagamento novos como plugins de um contrato estável.

## 2.3 Diagrama de módulos

```mermaid
flowchart TB
    canais["Site · Aplicativo · Marketplace"] --> gw["Gateway de API"]
    subgraph core["Backend Aurora (uma implantação, módulos com esquema próprio)"]
        direction TB
        cat["Catálogo e busca"]
        car["Carrinho"]
        ped["Pedidos (orquestra o fechamento)"]
        est["Estoque"]
        pag["Pagamentos (núcleo + plugins de provedor)"]
        ent["Entrega (núcleo + plugins de transportadora)"]
        fis["Nota fiscal"]
        noti["Notificações"]
        ped -->|"reservar / liberar"| est
        ped -->|"autorizar / estornar"| pag
        car -->|"preço e disponibilidade"| cat
        ped -.->|"PedidoConfirmado"| fis
        ped -.->|"PedidoConfirmado"| noti
        ped -.->|"PedidoConfirmado"| ent
        est -.->|"EstoqueAlterado"| cat
    end
    gw --> cat
    gw --> car
    gw --> ped
    pag --> provedor["Provedor de pagamento"]
    ent --> transp["Transportadora"]
    fis --> nfe["Emissor de nota fiscal"]
    imp["Importação do catálogo (pipes and filters)"] --> cat
```

**Texto alternativo:** diagrama de módulos. Os canais chegam pelo gateway aos módulos de Catálogo, Carrinho e Pedidos. Dentro da implantação única, Pedidos chama Estoque e Pagamentos de forma síncrona e publica PedidoConfirmado para Nota fiscal, Notificações e Entrega; Estoque publica EstoqueAlterado para o Catálogo. Pagamentos, Entrega e Nota fiscal falam com os sistemas externos. A importação do catálogo alimenta o módulo de Catálogo.

*Figura 1 — Módulos do backend da Loja Aurora no estilo inicial. Fonte: autor.*

**Leitura textual da figura:** o site, o aplicativo e o marketplace entram pelo gateway, que encaminha para Catálogo, Carrinho e Pedidos. Os oito módulos ficam numa única implantação, mas cada um tem seu próprio esquema no banco. As setas cheias são chamadas síncronas por interface interna: Pedidos reserva e libera estoque e autoriza e estorna pagamentos, e Carrinho consulta preço e disponibilidade no Catálogo. As setas tracejadas são eventos internos: Pedidos avisa Nota fiscal, Notificações e Entrega quando o pedido é confirmado, e Estoque avisa o Catálogo quando o saldo muda. Pagamentos, Entrega e Nota fiscal são os únicos módulos que falam com sistemas externos. A importação do catálogo é um pipeline à parte que grava no módulo de Catálogo.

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

Os fornecedores mandam arquivos com até milhares de itens, em formatos diferentes (CSV e JSON), poucas vezes por semana. Hoje a importação é um script único: quando um item falha, ninguém sabe em que etapa. Cada etapa vira um filtro com entrada, saída e rejeição explícitas.

```mermaid
flowchart LR
    arq["Arquivo do fornecedor"] --> f1["1. Ler e converter<br/>(CSV ou JSON para registro)"]
    f1 --> f2["2. Validar<br/>(SKU, EAN, preço, campos obrigatórios)"]
    f2 --> f3["3. Normalizar<br/>(unidades, categoria, texto)"]
    f3 --> f4["4. Enriquecer<br/>(imagens, dimensões para frete)"]
    f4 --> f5["5. Deduplicar<br/>(por EAN e SKU do fornecedor)"]
    f5 --> f6["6. Publicar no Catálogo"]
    f2 -. rejeição .-> rej[("Rejeições com etapa,<br/>linha e motivo")]
    f3 -. rejeição .-> rej
    f4 -. rejeição .-> rej
    f5 -. rejeição .-> rej
```

**Texto alternativo:** pipeline de seis filtros em sequência, do arquivo do fornecedor até a publicação no Catálogo: ler e converter, validar, normalizar, enriquecer, deduplicar e publicar. Os filtros de validar a deduplicar enviam itens rejeitados para um registro de rejeições com etapa, linha e motivo.

*Figura 2 — Importação do catálogo como pipes and filters. Fonte: autor.*

**Leitura textual da figura:** o arquivo do fornecedor passa por seis filtros. O primeiro lê o arquivo e converte cada linha em um registro padrão, qualquer que seja o formato de origem. O segundo valida SKU, EAN, preço e campos obrigatórios. O terceiro normaliza unidades, categoria e texto. O quarto enriquece o item com imagens e dimensões usadas no cálculo de frete. O quinto remove duplicados. O sexto publica no módulo de Catálogo. Do segundo ao quinto filtro, um item recusado vai para o registro de rejeições, com a etapa, a linha do arquivo e o motivo.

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

- O primeiro passo da migração é organizar o código atual nesses oito módulos e separar os esquemas, ainda numa implantação só. Isso já reduz a disputa do incidente I1, porque o Catálogo passa a ter réplica de leitura e cache próprios.
- A separação física de alguns módulos em serviços é decidida na [Parte 4](4-servicos-e-dados.md), com base nas medidas dos cenários. O [ADR-003](../adr/ADR-003-decomposicao-em-servicos.md) substitui o ADR-001 nessa parte.

## Referências

- Material da disciplina, Módulo 1: padrões e decisões, caso real Prime Video.
- RICHARDS, Mark; FORD, Neal. *Fundamentals of Software Architecture*. O'Reilly, 2020.
