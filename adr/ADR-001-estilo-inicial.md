# ADR-001 — Monólito modular como estilo inicial do backend

**Estado:** substituída pelo [ADR-003](ADR-003-decomposicao-em-servicos.md) na parte que trata da unidade de implantação. A organização por módulos e as regras de fronteira continuam valendo.

**Data:** 2026-12-14

## Contexto

A aplicação única da Loja Aurora atende site, aplicativo e marketplace com um banco compartilhado por todas as capacidades. Esse banco foi a causa do incidente I1 (lentidão na Black Friday). A equipe tem três times de cinco pessoas e nenhum time de infraestrutura. A decisão trata do estilo de organização do backend novo no primeiro momento da migração. A escolha de quais partes viram serviços separados fica fora deste registro.

## Forças

- **C1 · Desempenho no pico:** a carga de leitura do catálogo não pode disputar recursos com o fechamento de pedidos.
- **C4 · Modificabilidade:** uma mudança de regra deve ficar em um módulo, com um time dono.
- **Operação:** sem time de infraestrutura, cada unidade de implantação a mais custa monitoração, esteira, banco e plantão.
- **C2 · Estoque:** a reserva de estoque precisa de consistência forte no fechamento.

## Alternativas

| Alternativa | Contenção no pico | Alteração de regra | Operação |
| --- | --- | --- | --- |
| Camadas | Busca e pedidos ainda disputam o banco se a separação for apenas no código. | A regra pode exigir mudanças na API, na aplicação e na persistência. | Uma única implantação simplifica a publicação, mas reúne mudanças de todos os times. |
| Microkernel | Os plugins compartilham os recursos do núcleo. | Uma nova transportadora entra como plugin se a interface de frete já atender ao contrato. | É preciso manter os plugins compatíveis a cada mudança no núcleo. |
| Serviços desde o início | A equipe pode aumentar a capacidade do catálogo sem replicar Pedidos. | Cada serviço pode ser publicado separadamente se os contratos forem compatíveis. | A equipe assume chamadas de rede, monitoramento e recuperação de falhas desde a primeira entrega. |
| Monólito modular | Cache e réplicas reduzem leituras no banco principal, mas os módulos ainda disputam CPU. | Uma regra de reserva muda dentro de Estoque, preservando a interface usada por Pedidos. | Uma implantação atende aos três times. Testes de dependência ajudam a manter os módulos separados. |

Para os três times, uma implantação inicial reduz o trabalho operacional. Se o catálogo continuar afetando o fechamento, separar os módulos com maior disputa passa a compensar o custo da rede.

## Decisão

Adotar o **monólito modular** como estilo inicial, com camadas dentro de cada módulo e microkernel nos adaptadores de pagamento e transportadora.

O caso do **Prime Video** é o argumento central. A equipe de monitoramento de transmissões desenhou o serviço como componentes *serverless* distribuídos, orquestrados por Step Functions e trocando dados pelo S3. A arquitetura bateu em um limite de escala com cerca de 5% da carga esperada, e o custo vinha justamente da comunicação entre as partes. Quando a equipe juntou tudo em um único processo, o custo de infraestrutura caiu mais de 90%. A lição para a Loja Aurora é que distribuir antes de medir troca um problema conhecido (o banco compartilhado) por outros que a equipe ainda não sabe operar: rede, falha parcial e consistência entre serviços. Os esquemas deixam claro quem pode alterar cada dado. A disputa pelos mesmos recursos físicos ainda depende de cache, réplicas e, se preciso, separação física.

O caso não prova que monólito é sempre melhor. O próprio artigo do Prime Video diz que a primeira versão distribuída foi uma boa escolha para construir rápido. O que ele mostra é que a unidade de implantação deve seguir uma necessidade medida, e por isso este ADR já define o gatilho de revisão.

## Consequências

- **Positivas:** uma esteira, um processo para monitorar e transações locais (inclusive a reserva de estoque). Cada módulo pode ganhar réplica de leitura e cache sem afetar os outros.
- **Negativas:** todos os módulos escalam juntos e uma falha grave no processo derruba tudo. Uma implantação ruim de um time afeta os outros.
- **Trabalho adicional:** configurar o `import-linter` na esteira, separar os esquemas e os usuários do banco e criar o arquivo `CODEOWNERS`.
- **Risco aceito:** módulos podem acabar lendo dados uns dos outros. A verificação automática de dependências reduz esse risco.

## Evidências

- [Caso Prime Video no Módulo 1](https://marco-mendes.github.io/arquitetura-software/modulo-1-visao-geral/casos-reais/) e [aplicação à Loja Aurora](../docs/2-estilo-e-estrutura.md).
- A [POC 1](../poc/1-api-de-pedidos/) implementa o módulo de Pedidos em camadas, com o domínio sem dependência de framework.
- Verificação proposta para a esteira de produção com `import-linter`, ainda fora das POCs.
- Medição planejada de p95 por módulo para verificar se um módulo isolado ainda sofre com a carga dos outros.

## Revisão

Reavaliar quando ocorrer qualquer um destes eventos:

- um teste de carga com o perfil de C1 mostrar o p95 da página de produto acima de 300 ms por causa de outro módulo;
- um time precisar implantar mais de uma vez por semana e for bloqueado pela implantação de outro time;
- um módulo precisar de um modelo de execução diferente, como função acionada por evento.

A análise da Parte 4 concluiu que a diferença de carga entre catálogo e pedidos no pico (hipótese de 500 visualizações para cada pedido) e a falha externa do incidente I4 justificam separar algumas partes em serviços. Isso levou ao [ADR-003](ADR-003-decomposicao-em-servicos.md).
