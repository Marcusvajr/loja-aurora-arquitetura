# ADR-003 — Cinco serviços com banco próprio e SAGA orquestrada no fechamento

**Estado:** aceita. Substitui o [ADR-001](ADR-001-estilo-inicial.md) na parte que trata da unidade de implantação.

**Data:** 2026-12-15

## Contexto

O ADR-001 começou com um monólito modular e definiu gatilhos para revisar. A Parte 4 mostrou que três forças pedem separação física de algumas partes: a escala do catálogo é cerca de 500 vezes a dos pedidos no pico, uma integração externa lenta não pode parar a venda (I4) e só a reserva de estoque precisa de consistência forte (C2). A decisão trata de quantas unidades de implantação o backend terá, quem é dono de cada dado e como o fechamento coordena serviços com bancos diferentes. A tecnologia de mensageria fica no ADR-005 e o modelo de execução no ADR-006.

## Forças

- **C1 · Pico:** escalar o catálogo sem escalar o resto e sem disputar o banco das reservas.
- **C2 · Estoque:** reserva com consistência forte.
- **C6 · Falha externa:** a venda continua quando a transportadora ou o emissor de NF-e estão fora.
- **C4 · Modificabilidade:** cada time implanta o que é seu sem esperar os outros.
- **Operação:** sem time de infraestrutura, cada serviço a mais custa esteira, banco, alarme e plantão.

## Alternativas

1. **Manter o monólito modular (ADR-001).** Menor custo de operação, mas o catálogo e o fechamento continuam escalando e caindo juntos.
2. **Microsserviços por contexto (nove serviços).** Máxima autonomia, mas três times de cinco pessoas teriam três serviços cada, com chamadas remotas entre contextos que mudam juntos (por exemplo, Pedidos e Pagamentos). Risco alto de monólito distribuído.
3. **Cinco serviços agrupados por escala e por tolerância a falha.** Vitrine, Pedidos, Estoque, Pagamentos e Pós-venda, cada um com banco próprio. Pedidos orquestra o fechamento por SAGA.
4. **Dois serviços (leitura e escrita).** Resolve o C1, mas deixa a integração externa dentro do fechamento (não resolve o I4).

## Decisão

Adotar a alternativa 3: **cinco unidades de implantação, banco por serviço e SAGA orquestrada pelo serviço de Pedidos**, com a disponibilidade da vitrine montada por CQRS a partir de eventos do Estoque.

O caso da **Netflix** é o argumento principal. Em agosto de 2008, uma corrupção no banco relacional central, com escala vertical, deixou a empresa três dias sem enviar DVDs, e a falha atingiu a operação inteira. A Netflix concluiu que um banco único não acompanharia o crescimento e, durante sete anos, reconstruiu a plataforma na nuvem com serviços donos dos próprios dados. O incidente I1 da Loja Aurora tem a mesma causa em escala menor: um banco compartilhado por todas as capacidades, em que um problema de carga numa parte afeta todas. Por isso a regra central deste ADR é que nenhum serviço lê o banco de outro.

O caso também ajuda a limitar a decisão. A Netflix chegou a uma arquitetura ativa-ativa em várias regiões e a ferramentas como Chaos Monkey e Chaos Kong, com centenas de engenheiros e um ferramental próprio de entrega. O material da disciplina lembra que o Chaos Monkey depende do Spinnaker: copiar a ferramenta sem a plataforma e as práticas reproduz só uma parte do método. A Loja Aurora tem 15 pessoas. Por isso a decisão separa só onde há força medida (cinco serviços, não nove) e adota a parte do método que cabe na equipe: prazo, disjuntor e compensação em toda chamada síncrona, testados na POC 2.

## Consequências

- **Positivas:** o catálogo escala sozinho (C1); a reserva de estoque continua sendo uma transação local (C2); o Pós-venda pode ficar fora do ar sem parar a venda (C6); cada time tem serviços próprios.
- **Negativas:** surgem falhas parciais, chamadas remotas e consistência eventual entre Estoque e Vitrine. Um pedido pode ficar em `requer_intervencao`, que exige uma fila de atendimento. Consultas que cruzam serviços passam a exigir API ou cópia por evento.
- **Trabalho adicional:** chassi com prazo, disjuntor e correlação; outbox no serviço de Pedidos; inbox nos consumidores; uma tela de atendimento para pedidos em `requer_intervencao`.
- **Risco aceito:** atraso de até 5 s no saldo exibido na vitrine.

## Evidências

- [POC 2](../poc/2-fechamento-de-pedido/evidencia.md): pagamento recusado com estoque liberado, disjuntor abrindo e fechando, compensação que falha indo para `requer_intervencao` e evento repetido gerando uma só nota fiscal.
- Teste de concorrência do cenário C2 (planejado para a fase 2 da migração): 1.000 tentativas concorrentes sobre um SKU com saldo 1 devem gerar exatamente um pedido confirmado.

## Revisão

Reavaliar se:

- um contexto dentro de uma unidade precisar escalar ou implantar de forma independente (por exemplo, Fiscal com volume muito diferente de Notificações);
- dois serviços passarem a mudar sempre juntos, sinal de que a fronteira está errada e eles devem voltar a ser um só;
- mais de 1% dos pedidos cair em `requer_intervencao` num mês.
