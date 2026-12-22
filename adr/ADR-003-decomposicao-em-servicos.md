# ADR-003 — Cinco serviços com banco próprio e SAGA orquestrada no fechamento

**Estado:** aceita. Substitui o [ADR-001](ADR-001-estilo-inicial.md) na parte que trata da unidade de implantação.

**Data:** 2026-12-14

## Contexto

O ADR-001 começou com um monólito modular e definiu gatilhos para revisar. A Parte 4 mostrou que três forças pedem separação física de algumas partes: o cenário de teste estima 500 visualizações por pedido, uma integração externa lenta não pode parar a venda (I4) e a reserva precisa de consistência forte mesmo quando a Vitrine exibe um saldo defasado (C2). A decisão trata de quantos serviços de negócio o backend terá, quem é dono de cada dado e como o fechamento coordena serviços com bancos diferentes. A tecnologia de mensageria fica no ADR-005 e o modelo de execução no ADR-006.

## Forças

- **C1 · Pico:** escalar o catálogo sem escalar o resto e sem disputar o banco das reservas.
- **C2 · Estoque:** reserva com consistência forte.
- **C6 · Falha externa:** a venda continua para compras elegíveis durante a queda da transportadora. A emissão da NF-e pode aguardar a recuperação do emissor.
- **C4 · Modificabilidade:** cada time implanta o que é seu sem esperar os outros.
- **Operação:** sem time de infraestrutura, cada serviço a mais custa esteira, banco, alarme e plantão.

## Alternativas

| Alternativa | Pico de leitura | Falha externa | Operação e consistência | Implantação por time |
| --- | --- | --- | --- | --- |
| Monólito modular | Para ampliar o catálogo, a equipe replica também os módulos de fechamento. | Uma chamada lenta pode consumir recursos do mesmo processo que recebe pedidos. | As transações locais simplificam a reserva. Uma implantação afeta todos os módulos. | Os três times dependem da mesma publicação. |
| Nove serviços | Cada capacidade pode escalar conforme sua demanda. | O isolamento por domínio reduz o impacto de falhas, desde que as chamadas tenham prazo. | Mais integrações exigem rastreamento e compensações entre serviços. | Cada capacidade é publicada sozinha, com nove esteiras para três times. |
| Cinco serviços | A Vitrine ganha réplicas sem aumentar as instâncias de Pagamentos. | As filas permitem que o Pós-venda espere a recuperação da transportadora. | Estoque decide a reserva localmente. Pedidos coordena as compensações por SAGA. | Cada time publica os próprios serviços se os contratos forem compatíveis. |
| Leitura e escrita | A consulta do catálogo usa uma projeção que pode escalar separadamente. | Uma integração externa ainda pode bloquear todas as operações de escrita. | Duas implantações reduzem o trabalho operacional, mas a equipe precisa acompanhar o atraso das projeções. | Os times de Pedidos e de Operações ainda dividem a implantação de escrita. |

O ganho de separar Vitrine e Pós-venda justifica coordenar o fechamento entre serviços. Dividir também Fiscal, Entrega e Notificações só se justifica quando precisarem de ritmos de implantação ou escala próprios.

## Decisão

Adotar **cinco serviços de negócio, banco por serviço e SAGA orquestrada pelo serviço de Pedidos**, com a disponibilidade da vitrine montada por CQRS a partir de eventos do Estoque.

O caso da **Netflix** é o argumento principal. Em agosto de 2008, uma corrupção no banco relacional central, com escala vertical, deixou a empresa três dias sem enviar DVDs, e a falha atingiu a operação inteira. A Netflix concluiu que um banco único não acompanharia o crescimento e, durante sete anos, reconstruiu a plataforma na nuvem com serviços donos dos próprios dados. Na Aurora, a falha foi disputa de recursos, enquanto na Netflix houve corrupção de dados. O ponto em comum é o alcance do problema quando várias capacidades dependem da mesma base. Por isso a regra central deste ADR é que nenhum serviço lê o banco de outro.

O exemplo da Netflix ajuda a justificar o isolamento dos dados, mas não determina quantos serviços a Aurora deve operar. Os três times assumem cinco unidades. Vitrine absorve as leituras, Estoque decide se há saldo, Pagamentos isola o provedor, Pedidos coordena a compra e Pós-venda reúne Entrega, Fiscal e Notificações.

A cotação de frete é a única chamada síncrona da compra ao Pós-venda. A Vitrine a faz no carrinho, antes do fechamento. Se o Pós-venda não responder, ela usa a cópia da tabela de contingência ([Parte 3](../docs/3-apis-e-integracoes.md)). A cópia só atende destinos e pacotes cobertos durante a vigência da tabela. Se não houver cotação válida, a compra para no carrinho, antes de reservar estoque ou autorizar o pagamento.

A coreografia deixaria cada serviço reagir ao passo anterior. Para o atendimento, isso exigiria reconstruir o fechamento em vários consumidores (I6). Com a orquestração, Pedidos registra cada passo. Uma recusa libera o estoque. Se o resultado continuar incerto, a reserva permanece até a conciliação. Se a gravação falhar após a autorização, a SAGA tenta estornar antes de liberar o saldo.

## Consequências

- **Positivas:** o catálogo escala sozinho (C1); a reserva de estoque continua sendo uma transação local (C2); as compras elegíveis continuam durante a queda do Pós-venda (C6); cada time tem serviços próprios.
- **Negativas:** surgem falhas parciais, chamadas remotas e consistência eventual entre Estoque e Vitrine. Um pedido pode ficar em `requer_intervencao`, que exige uma fila de atendimento. Consultas que cruzam serviços passam a exigir API ou cópia por evento.
- **Trabalho adicional:** chassi com prazo, disjuntor e correlação; outbox em Pedidos, Estoque e Pós-venda; inbox nos consumidores; uma tela de atendimento para pedidos em `requer_intervencao`.
- **Risco aceito:** o frete de contingência pode diferir do valor cobrado pela transportadora. A Vitrine pode exibir saldo defasado. A meta proposta é limitar o atraso a 5 s. Somente Estoque confirma a reserva.

## Evidências

- [Caso Netflix no Módulo 3](https://marco-mendes.github.io/arquitetura-software/modulo-3-servicos/casos-reais/) e [aplicação à Loja Aurora](../docs/4-servicos-e-dados.md).
- [POC 2](../poc/2-fechamento-de-pedido/evidencia.md): pagamento recusado com estoque liberado, disjuntor abrindo e fechando, compensação que falha indo para `requer_intervencao` e evento repetido gerando uma só nota fiscal.
- Nos [testes do fechamento](../poc/2-fechamento-de-pedido/tests/test_fechamento.py), `test_disputa_pela_ultima_unidade` executa 1.000 tentativas com 16 trabalhadores e registra uma reserva e uma autorização em memória. `test_falha_local_apos_autorizacao` cobre o estorno concluído e o pendente.
- O [fluxo integrado](../fluxo_integrado.py) usa um adaptador local. A disputa no PostgreSQL, o atraso da projeção de saldo, a cotação de frete com o Pós-venda parado e o efeito de uma falha real de rede ainda precisam de ensaio.

## Revisão

A equipe deve reavaliar a decisão nestas situações.

- O Fiscal precisa escalar separadamente para cumprir a meta de emitir 99% das notas em até dez minutos.
- Uma mudança prevista para um módulo exige implantação conjunta de dois serviços e ultrapassa os dois dias úteis de C4.
- A proporção de pedidos em `requer_intervencao` supera 1% no mês. Esse limiar é uma hipótese operacional. Investigar os motivos da intervenção antes de alterar as fronteiras.
