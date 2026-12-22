# ADR-001 — Monólito modular como estilo inicial do backend

**Estado:** substituída pelo [ADR-003](ADR-003-decomposicao-em-servicos.md) na parte que trata da unidade de implantação. A organização por módulos e as regras de fronteira continuam valendo.

**Data:** 2026-12-14

## Contexto

A aplicação única da Loja Aurora atende site, aplicativo e marketplace com um banco compartilhado por todas as capacidades. Na Black Friday, a disputa por recursos entre busca, carrinho e fechamento deixou a página de produto lenta (I1). A equipe tem três times de cinco pessoas e nenhum time de infraestrutura. A decisão trata do estilo de organização do backend novo no primeiro momento da migração. A escolha de quais partes viram serviços separados fica fora deste registro.

## Forças

- **C1 · Desempenho no pico:** a carga de leitura do catálogo não pode disputar recursos com o fechamento de pedidos.
- **C4 · Modificabilidade:** uma mudança de regra deve ficar em um módulo, com um time dono.
- **Operação:** sem time de infraestrutura, cada unidade de implantação a mais custa monitoração, esteira, banco e plantão.
- **C2 · Estoque:** a reserva de estoque precisa de consistência forte no fechamento.

## Alternativas

| Alternativa | Contenção no pico | Alteração de regra | Operação | Reserva de estoque |
| --- | --- | --- | --- | --- |
| Camadas | Busca e pedidos ainda disputam o banco se a separação for apenas no código. | A regra pode exigir mudanças na API, na aplicação e na persistência. | Uma única implantação simplifica a publicação, mas reúne mudanças de todos os times. | A reserva pode usar uma transação local no banco único. |
| Microkernel | Os plugins compartilham os recursos do núcleo. | Uma nova transportadora entra como plugin se a interface de frete já atender ao contrato. | É preciso manter os plugins compatíveis a cada mudança no núcleo. | A transação local funciona se o saldo ficar no núcleo, e não em um plugin. |
| Serviços desde o início | A equipe pode aumentar a capacidade do catálogo sem replicar Pedidos. | Cada serviço pode ser publicado separadamente se os contratos forem compatíveis. | A equipe assume chamadas de rede, monitoramento e recuperação de falhas desde a primeira entrega. | A reserva é local em Estoque, mas o fechamento passa a exigir compensação entre serviços. |
| Monólito modular | Cache e réplicas reduzem leituras no banco principal, mas os módulos ainda disputam CPU. | Uma regra de reserva muda dentro de Estoque, preservando a interface usada por Pedidos. | Uma implantação atende aos três times. Testes de dependência ajudam a manter os módulos separados. | Estoque verifica o saldo e reserva na mesma transação. |

Para os três times, uma implantação inicial reduz o trabalho operacional. Se o catálogo continuar afetando o fechamento, separar os módulos com maior disputa passa a compensar o custo da rede.

## Decisão

Adotar o **monólito modular** como estilo inicial, com camadas dentro de cada módulo e microkernel nos adaptadores de pagamento e transportadora.

No **Prime Video**, o problema estava no monitoramento de transmissões. A equipe dividiu o serviço em componentes *serverless* distribuídos, orquestrados por Step Functions e trocando dados pelo S3. A arquitetura bateu em um limite de escala com cerca de 5% da carga esperada, e o custo vinha justamente da comunicação entre as partes. Quando a equipe juntou tudo em um único processo, o custo de infraestrutura caiu mais de 90%. A lição para a Loja Aurora é que distribuir antes de medir troca um problema conhecido (o banco compartilhado) por outros que a equipe ainda não sabe operar: rede, falha parcial e consistência entre serviços. Os esquemas deixam claro quem pode alterar cada dado. A disputa pelos mesmos recursos físicos ainda depende de cache, réplicas e, se preciso, separação física.

A redução de custo observada no Prime Video não serve como previsão para a Aurora. Aqui a comparação deve usar a latência do catálogo e do fechamento sob a mesma carga.

## Consequências

- **Positivas:** uma esteira, um processo para monitorar e transações locais (inclusive a reserva de estoque). O Catálogo pode atender parte das leituras por cache e réplica, mas ainda divide recursos com os outros módulos.
- **Negativas:** todos os módulos escalam juntos e uma falha grave no processo derruba tudo. Uma implantação ruim de um time afeta os outros.
- **Trabalho adicional:** configurar o `import-linter` na esteira, separar os esquemas e os usuários do banco e criar o arquivo `CODEOWNERS`.
- **Risco aceito:** módulos podem acabar lendo dados uns dos outros. O verificador de dependências identifica importações indevidas. As permissões do banco precisam impedir o acesso direto às tabelas de outro módulo.

## Evidências

- [Caso Prime Video no Módulo 1](https://marco-mendes.github.io/arquitetura-software/modulo-1-visao-geral/casos-reais/) e [aplicação à Loja Aurora](../docs/2-estilo-e-estrutura.md).
- Na [POC 1](../poc/1-api-de-pedidos/tests/test_api_pedidos.py), os testes de cálculo do total e de pedido vazio exercitam o [domínio](../poc/1-api-de-pedidos/pedidos/dominio/pedido.py) sem iniciar o gateway. A prova cobre um módulo, não a integração dos oito.
- Verificação proposta para a esteira de produção com `import-linter`, ainda fora das POCs.
- **Ensaio proposto para C1.** Manter 120 pedidos por minuto por uma hora. Comparar o fechamento com e sem a carga estimada de 1.000 visualizações por segundo e observar CPU, disco e conexões do banco.

## Revisão

A equipe deve reavaliar a implantação inicial nestas situações.

- O ensaio de C1 indica que a disputa entre módulos eleva o p95 da página de produto acima de 300 ms ou o do POST de pedidos acima de 800 ms, mesmo com cache e réplica de leitura.
- Uma alteração isolada fica mais de dois dias úteis sem chegar à produção por depender da publicação de outro time (C4).
- Um módulo precisa de um modelo de execução diferente, como função acionada por evento.

O [ADR-003](ADR-003-decomposicao-em-servicos.md) define o destino da migração. A proposta de extração considera o incidente I4 e a hipótese de 500 visualizações por pedido. A equipe ainda precisa medir a contenção antes de ampliar a implantação.
