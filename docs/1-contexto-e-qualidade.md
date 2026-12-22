# Parte 1 · Contexto e qualidade

Esta parte delimita o backend da Loja Aurora, quem depende dele e de quem ele depende, e transforma os seis incidentes do último ano em cenários de qualidade com medida. As partes seguintes usam esses cenários como régua para comparar alternativas.

## 1.1 Situação atual e problema

A Loja Aurora vende utilidades domésticas e pequenos eletrônicos há oito anos. Hoje uma única aplicação atende o site, o aplicativo móvel e um marketplace parceiro, com um único banco de dados compartilhado por busca, carrinho e pedidos.

| Dado | Valor |
| --- | --- |
| Itens no catálogo | 40 mil |
| Pedidos por dia (média) | 3 mil |
| Pedidos no último dia de Black Friday | 28 mil |
| Pico de pedidos | 120 por minuto (2 por segundo) |
| Equipe | 3 times de 5 pessoas, sem time de infraestrutura |

A diretoria aprovou a nova arquitetura depois de seis incidentes. Cada um aponta um atributo de qualidade que a solução precisa proteger.

| # | Incidente | Atributo | Parte que responde |
| --- | --- | --- | --- |
| I1 | Página de produto lenta na Black Friday, porque busca, carrinho e pedido disputam o mesmo banco | Desempenho e disponibilidade no pico | 2, 4 e 7 |
| I2 | Clique duplo em "Finalizar compra" gerou dois pedidos e duas autorizações de pagamento | Efeito único (idempotência) | 3, 4 e 6 |
| I3 | Site exibiu itens já vendidos e 312 pedidos foram cancelados | Consistência do estoque | 4 |
| I4 | Compra parada nos 40 minutos em que a transportadora ficou fora do ar | Disponibilidade diante de falha externa | 3 e 4 |
| I5 | Versão antiga do aplicativo deixou de exibir pedidos quando um campo mudou de nome | Evolução de contrato | 3 e 5 |
| I6 | A equipe levou dois dias para achar em qual sistema um pedido falhou | Rastreabilidade | 5 |

## 1.2 Escopo

**Dentro do escopo:** catálogo, carrinho, pedidos, pagamentos, estoque, entrega, nota fiscal e notificações.

**Fora do escopo:** recomendação de produtos, marketing e contabilidade.

**Restrições:**

- Os dados pessoais do cliente seguem a LGPD (finalidade, minimização, direito de acesso e eliminação).
- Os dados do meio de pagamento ficam somente no provedor de pagamento. O backend guarda apenas o identificador da transação e o resultado da autorização.
- A equipe é pequena e não tem time de infraestrutura, o que favorece serviços gerenciados e poucas unidades de implantação.

## 1.3 Diagrama de contexto

```mermaid
flowchart LR
    accTitle: Contexto da Loja Aurora
    accDescr: Cliente, atendimento, logística e marketplace usam o backend, que integra o provedor de pagamento, a transportadora e o emissor fiscal.
    cliente["Cliente (site e aplicativo)"]
    atendimento["Atendimento"]
    logistica["Operação logística (coletores do CD)"]
    marketplace["Marketplace parceiro"]

    subgraph aurora["Backend da Loja Aurora"]
        backend["Operação de venda e pós-venda"]
    end

    pagamento["Provedor de pagamento"]
    transportadora["Transportadora"]
    nfe["Emissor de nota fiscal"]

    cliente -->|"navega, compra e acompanha pedidos"| backend
    atendimento -->|"consulta e corrige pedidos"| backend
    logistica -->|"separa, embala e expede"| backend
    marketplace -->|"publica ofertas e envia pedidos"| backend
    backend -->|"autoriza, captura e estorna"| pagamento
    backend -->|"cota frete e solicita coleta"| transportadora
    backend -->|"solicita emissão ou cancelamento"| nfe
    backend -.->|"e-mail e push"| cliente
```

*Figura 1 — Contexto do backend da Loja Aurora. Fonte: enunciado do projeto integrador, adaptado para a Loja Aurora.*

**Leitura textual da figura:** no centro está o backend que será redesenhado, com as oito capacidades em escopo. Quatro atores o usam: o cliente, pelo site e pelo aplicativo, para navegar, comprar e acompanhar pedidos; o atendimento, para consultar e corrigir pedidos; a operação logística, pelos coletores do centro de distribuição, para separar e expedir; e o marketplace parceiro, que publica ofertas e envia pedidos. O backend depende de três sistemas externos: o provedor de pagamento, a transportadora e o emissor de nota fiscal. O backend também envia notificações ao cliente.

### Atores e sistemas externos

| Elemento | Tipo | O que troca com o backend | Observação |
| --- | --- | --- | --- |
| Cliente (site e aplicativo) | Pessoa | Catálogo, carrinho, pedido, acompanhamento | Versões antigas do aplicativo continuam em uso (I5) |
| Atendimento | Pessoa | Consulta e correção de pedidos | Precisa ver onde um pedido parou (I6) |
| Operação logística | Pessoa e dispositivo | Separação, expedição, baixa de estoque | Coletores com rede instável no CD |
| Marketplace parceiro | Sistema | Ofertas, estoque disponível e pedidos | Consumidor que a loja não controla |
| Provedor de pagamento | Sistema externo | Autorização, captura e estorno | Único lugar com dados do cartão |
| Transportadora | Sistema externo | Cotação de frete, coleta e rastreio | Ficou 40 minutos fora do ar (I4) |
| Emissor de nota fiscal | Sistema externo | Emissão e cancelamento de NF-e | Emissão pode ser assíncrona |

## 1.4 Cenários de qualidade

Cada cenário segue as seis partes do material da disciplina: fonte, estímulo, ambiente, artefato, resposta e medida. Os volumes de pedidos, o porte da equipe e os incidentes vêm do enunciado. Os limites de tempo, cotas, percentuais, prazos de retenção e perfis de leitura nas sete partes são hipóteses de projeto. A equipe deve validá-los em homologação antes de assumir compromissos com a operação.

### C1 · Desempenho no pico (I1)

```text
Fonte do estímulo: clientes no site, no aplicativo e no marketplace
Estímulo: 120 pedidos por minuto e cerca de 60 mil visualizações de produto por minuto (suposição: 500 visualizações por pedido)
Ambiente: pico de Black Friday, com todos os serviços no ar
Artefato: catálogo (página de produto e busca) e API de Pedidos
Resposta: a página de produto e o registro inicial do pedido respondem sem que a carga de um afete o outro
Medida: p95 da página de produto até 300 ms e p95 de POST /v1/pedidos até 800 ms, com até 0,5% de erros 5xx, sustentados por 60 minutos
```

**Como medir:** teste de carga (por exemplo, k6 ou Locust) com o perfil acima contra o ambiente de homologação, e métricas de latência por percentil coletadas no gateway.

### C2 · Consistência do estoque (I3)

```text
Fonte do estímulo: dois ou mais clientes
Estímulo: compram ao mesmo tempo a última unidade disponível de um item
Ambiente: pico, com 120 pedidos por minuto
Artefato: estoque e SAGA de fechamento de pedido
Resposta: só um pedido reserva a unidade; os demais recebem "indisponível" antes do pagamento ser autorizado, e o catálogo deixa de exibir o item como disponível
Medida: zero pedidos confirmados sem estoque em 1.000 tentativas concorrentes; catálogo atualizado em até 5 segundos após a reserva (suposição)
```

**Como medir:** teste concorrente que dispara N pedidos para um item com estoque 1 e conta pedidos confirmados; carimbo de tempo do evento de reserva comparado à atualização da leitura do catálogo.

### C3 · Evolução de contrato (I5)

```text
Fonte do estímulo: time de Pedidos
Estímulo: renomeia ou acrescenta um campo na resposta da API de Pedidos
Ambiente: evolução, com as duas últimas versões do aplicativo ainda em uso
Artefato: contrato da API de Pedidos (openapi.yaml) e o evento PedidoConfirmado
Resposta: a mudança compatível é publicada sem quebrar consumidores; a mudança incompatível é barrada na esteira e só sai como nova versão
Medida: 100% das mudanças incompatíveis detectadas pela verificação de contrato antes da implantação; versão anterior mantida por pelo menos 6 meses (suposição) e retirada somente quando o uso cair abaixo de 2% das chamadas
```

**Como medir:** comparação automática do `openapi.yaml` novo com o publicado (por exemplo, oasdiff) na esteira, e métrica de chamadas por versão no gateway.

### C4 · Modificabilidade (I1 e organização dos times)

```text
Fonte do estímulo: um dos três times
Estímulo: precisa mudar uma regra de uma capacidade, por exemplo o cálculo de frete ou uma nova forma de pagamento
Ambiente: desenvolvimento normal, com os outros dois times trabalhando em paralelo
Artefato: módulo da capacidade afetada
Resposta: a mudança fica restrita ao módulo dono da capacidade e é implantada sem coordenar com os outros times
Medida: mudança feita em 1 módulo, sem alteração em outros módulos, e implantada em produção em até 2 dias úteis (suposição)
```

**Como medir:** contagem de módulos tocados por mudança no histórico do Git, verificação automática de dependências entre módulos e tempo entre o merge e a implantação registrado na esteira.

### Cenários complementares

O enunciado pede quatro cenários. Os outros três incidentes também viram cenários, detalhados nas partes que os resolvem:

| Cenário | Incidente | Medida resumida | Detalhado na |
| --- | --- | --- | --- |
| C5 · Efeito único | I2 | Mesma `Idempotency-Key` repetida 10 vezes gera 1 pedido e 1 autorização | A POC 1 testa dez criações concorrentes. O ensaio integrado mede a autorização com dois cliques. Falta repetir as dez chamadas de ponta a ponta |
| C6 · Falha externa | I4 | Com a transportadora fora do ar por 40 minutos, 100% das compras elegíveis continuam sendo aceitas e a cotação usa tabela de contingência | Partes 3 e 4, exercício de contingência proposto |
| C7 · Rastreabilidade | I6 | O atendimento localiza em qual serviço um pedido falhou em até 5 minutos, a partir do número do pedido | A POC 1 mostra correlação nos logs. Falta cronometrar a investigação com a equipe de atendimento |

**O que já foi exercitado.** A [POC 1](../poc/1-api-de-pedidos/evidencia.md) cobre a tentativa de renomear um campo e o clique repetido. A [POC 2](../poc/2-fechamento-de-pedido/evidencia.md) testa a disputa pelo último item em memória e o percurso integrado de dois cliques até uma nota. A latência de pico, os cinco segundos para refletir o saldo, o prazo de mudança e os tempos de suporte e contingência ainda precisam de medição.

## 1.5 Prioridade dos atributos

| Prioridade | Atributo | Motivo |
| --- | --- | --- |
| Alta | Desempenho e disponibilidade no pico (C1) | Black Friday concentra receita e foi o incidente mais visível |
| Alta | Consistência do estoque e efeito único (C2, C5) | Pedido cancelado ou cobrado em dobro gera prejuízo direto e reclamação |
| Alta | Disponibilidade diante de falha externa (C6) | Três sistemas externos fora do controle da loja |
| Média | Evolução de contrato (C3) | Aplicativo e marketplace são consumidores que a loja não atualiza à força |
| Média | Modificabilidade (C4) | Três times precisam trabalhar sem se bloquear |
| Média | Rastreabilidade (C7) | Reduz o tempo de diagnóstico, mas não impede vendas |

**Tensões registradas:** separar catálogo e pedidos melhora C1 e C4, mas aumenta a necessidade de rastreabilidade (C7) e cria consistência eventual entre estoque e catálogo (C2). Essas tensões são tratadas nas Partes 2 e 4.

## Referências

- Enunciado do projeto integrador, Loja Aurora.
- Material da disciplina, [Atributos de qualidade](https://marco-mendes.github.io/arquitetura-software/referencia/atributos-de-qualidade/) e Módulo 1.
- BASS, Len; CLEMENTS, Paul; KAZMAN, Rick. *Software Architecture in Practice*. 4. ed. Addison-Wesley, 2021.
