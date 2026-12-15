# ADR-004 — Políticas transversais no gateway declarativo e implantação só pela esteira

**Estado:** aceita

**Data:** 2026-12-15

## Contexto

Com cinco serviços, dois BFFs e três tipos de consumidor externo, as políticas de identidade, escopo, limite de tráfego e correlação precisam ser iguais em todos os pontos de entrada. Hoje a aplicação única faz parte disso no código e parte não faz. A configuração e as implantações são feitas manualmente. Este registro decide onde ficam as políticas transversais e como elas e o código chegam à produção. As regras de negócio, como "este pedido é deste cliente", ficam nos serviços e estão fora deste registro.

## Forças

- **Consistência:** a mesma política tem de valer em todas as réplicas e em todos os serviços.
- **C7 · Rastreabilidade:** toda requisição precisa de um `correlation_id` desde a borda.
- **Segurança:** um serviço não pode ficar exposto porque alguém esqueceu de validar o token.
- **Autonomia dos times:** governança que exige aprovação central para tudo vira gargalo.
- **Operação:** sem time de infraestrutura, a configuração precisa ser simples e reproduzível.

## Alternativas

1. **Cada serviço aplica todas as políticas no próprio código.** Flexível, mas repete código em cinco serviços e dois BFFs, e basta um esquecer.
2. **Gateway configurado pela interface de administração.** Centraliza, mas a configuração vive só no gateway, sem histórico nem revisão, e cada réplica pode ficar diferente.
3. **Gateway declarativo (Kong DB-less) com configuração no Git, aplicada pela esteira, e serviços com o chassi para correlação e verificação de dono do recurso.**
4. ***Service mesh*** **(Istio ou Linkerd) para mTLS e políticas entre serviços.** Poderoso, mas é uma plataforma inteira para operar, e o modelo de execução escolhido no ADR-006 (ECS Fargate) não é Kubernetes.

## Decisão

Adotar a alternativa 3: **políticas transversais (token, escopo, limite e correlação) no gateway Kong em modo declarativo**, com a configuração versionada no Git, revisada em *pull request* e aplicada só pela esteira. **Toda implantação, de código ou de configuração, é feita pela esteira** com imagem imutável, e a esteira confere no fim que todas as réplicas estão na mesma versão.

O caso da **Knight Capital** é o argumento. Em 1º de agosto de 2012, a empresa perdeu mais de 460 milhões de dólares em 45 minutos. A causa foi uma implantação manual em oito servidores na qual um técnico deixou de atualizar um deles. O servidor esquecido ainda tinha um código desativado desde 2003, o Power Peg, que voltou a funcionar porque uma *flag* foi reaproveitada. Na tentativa de corrigir, a equipe removeu o código novo dos sete servidores corretos, o que espalhou o defeito para os oito. A SEC registrou que a empresa não tinha controles de governança de tecnologia suficientes para garantir uma implantação ordenada nem para impedir a ativação de código que não deveria mais estar em uso. O caso mostra três coisas que esta decisão trata:

- **Implantação manual gera réplicas diferentes.** Por isso a implantação é só pela esteira e a esteira confere a versão de todas as réplicas.
- **Código morto atrás de *flag* é risco.** Por isso a política da Parte 5 manda remover código sem uso e alerta sobre *flag* com mais de 90 dias.
- **Controles que existem mas não interrompem nada não protegem.** Os controles da Knight mostravam o problema sem parar o sistema. Por isso o limite de tráfego no gateway bloqueia (`429`) em vez de só registrar, e o alarme de SLO aciona o plantão automaticamente.

## Consequências

- **Positivas:** uma política escrita uma vez vale para todos os serviços; toda mudança de política tem histórico e revisão; todas as réplicas do gateway têm a mesma configuração.
- **Negativas:** o gateway vira ponto crítico e precisa de no mínimo duas réplicas em zonas diferentes. Mudanças de política passam por *pull request* e esteira, o que leva alguns minutos a mais que uma mudança manual.
- **Trabalho adicional:** decK (ferramenta de configuração declarativa do Kong) na esteira, testes da configuração do gateway em homologação e chassi com correlação e verificação de dono do recurso.
- **Risco aceito:** uma política errada no gateway afeta todos os serviços ao mesmo tempo. A mitigação é testar em homologação e liberar a configuração nova primeiro para uma réplica.

## Evidências

- [POC 1](../poc/1-api-de-pedidos/evidencia.md): o gateway devolve `401`, `403` e `429` antes de chegar à API, e o mesmo `correlation_id` aparece no log do gateway e da API.
- [`politicas.yaml`](../poc/1-api-de-pedidos/gateway/politicas.yaml) e [`kong.yml`](../poc/1-api-de-pedidos/gateway/kong.yml): políticas declaradas em arquivo versionado.
- O gateway da POC não sobe sem a variável de ambiente com o segredo, o que mostra o segredo fora do código.

## Revisão

Reavaliar se:

- o número de serviços passar de 15, ou se o modelo de execução mudar para Kubernetes (sinal a favor de *service mesh* para mTLS e políticas entre serviços);
- a latência adicionada pelo gateway passar de 20 ms no p95;
- algum time precisar de uma política que o gateway não consegue aplicar sem conhecer regra de negócio.
