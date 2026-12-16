# ADR-004 — Políticas transversais no gateway declarativo e implantação só pela esteira

**Estado:** aceita

**Data:** 2026-12-14

## Contexto

Com cinco serviços, dois BFFs e três tipos de consumidor externo, as políticas de identidade, escopo, limite de tráfego e correlação precisam ser iguais em todos os pontos de entrada. O enunciado não informa como a equipe implanta hoje. Uma alteração manual divergente entre réplicas é um risco a evitar. Este registro decide onde ficam as políticas transversais e como elas e o código chegam à produção. As regras de negócio, como "este pedido é deste cliente", ficam nos serviços e estão fora deste registro.

## Forças

- **Consistência:** a mesma política tem de valer em todas as réplicas e em todos os serviços.
- **C7 · Rastreabilidade:** toda requisição precisa de um `correlation_id` desde a borda.
- **Segurança:** um serviço não pode ficar exposto porque alguém esqueceu de validar o token.
- **Autonomia dos times:** governança que exige aprovação central para tudo vira gargalo.
- **Operação:** sem time de infraestrutura, a configuração precisa ser simples e reproduzível.

## Alternativas

| Alternativa | Uniformidade | Rastreabilidade da alteração | Custo operacional |
| --- | --- | --- | --- |
| Código de cada serviço | Cada time pode implementar uma regra de escopo de maneira diferente. | A investigação precisa comparar versões em vários repositórios. | Cada serviço testa e atualiza os mesmos controles de acesso. |
| Gateway manual | Centraliza regras, mas uma alteração isolada pode deixar réplicas divergentes. | A equipe depende do registro de auditoria para reconstruir a alteração. | A configuração inicial é rápida. A recuperação exige conferir a configuração ativa. |
| Gateway declarativo | A esteira compara a versão de cada réplica com a configuração aprovada. | O commit liga a regra ao histórico de revisão e implantação. | Cada mudança exige teste e plano de reversão, pois uma regra incorreta afeta vários canais. |
| Service mesh | Os proxies aplicam políticas internas. Os canais externos ainda precisam do gateway. | A análise precisa relacionar regras do plano de controle e versões aplicadas pelos proxies. | A equipe precisa operar e atualizar os proxies e o plano de controle. |

Concentrar a política no gateway facilita descobrir qual regra estava ativa durante um incidente. O risco de uma configuração atingir todos os canais torna a reversão tão importante quanto a publicação.

## Decisão

Adotar **políticas transversais (token, escopo, limite e correlação) no gateway Kong em modo declarativo**, com a configuração versionada no Git, revisada em *pull request* e aplicada só pela esteira. **Toda implantação, de código ou de configuração, é feita pela esteira** com imagem imutável, e a esteira confere no fim que todas as réplicas estão na mesma versão.

O caso da **Knight Capital** é o argumento. Em 1º de agosto de 2012, a empresa perdeu mais de 460 milhões de dólares em 45 minutos. A causa foi uma implantação manual em oito servidores na qual um técnico deixou de atualizar um deles. O servidor esquecido ainda tinha um código desativado desde 2003, o Power Peg, que voltou a funcionar porque uma *flag* foi reaproveitada. Na tentativa de corrigir, a equipe removeu o código novo dos sete servidores corretos, o que espalhou o defeito para os oito. A SEC registrou que a empresa não tinha controles de governança de tecnologia suficientes para garantir uma implantação ordenada nem para impedir a ativação de código que não deveria mais estar em uso. O caso mostra três coisas que esta decisão trata:

- **Implantação manual gera réplicas diferentes.** Por isso a implantação é só pela esteira e a esteira confere a versão de todas as réplicas.
- **Código morto atrás de *flag* é risco.** Por isso a política da Parte 5 manda remover código sem uso e alerta sobre *flag* com mais de 90 dias.
- **Controles que existem mas não interrompem nada não protegem.** Os controles da Knight mostravam o problema sem parar o sistema. Por isso o limite de tráfego no gateway bloqueia (`429`) em vez de só registrar, e o alarme de SLO aciona o plantão automaticamente.

## Consequências

- **Positivas:** uma política escrita uma vez vale para todos os serviços; toda mudança de política tem histórico e revisão; todas as réplicas do gateway têm a mesma configuração.
- **Negativas:** o gateway vira ponto crítico e precisa de no mínimo duas réplicas em zonas diferentes. Mudanças de política passam por *pull request* e esteira, o que leva alguns minutos a mais que uma mudança manual.
- **Trabalho adicional:** validação da configuração declarativa do Kong na esteira, testes da configuração do gateway em homologação e chassi com correlação e verificação de dono do recurso.
- **Risco aceito:** uma política errada no gateway afeta todos os serviços ao mesmo tempo. A mitigação é testar em homologação e liberar a configuração nova primeiro para uma réplica.

## Evidências

- [Caso Knight Capital no Módulo 4](https://marco-mendes.github.io/arquitetura-software/modulo-4-governanca/casos-reais/) e [aplicação à Loja Aurora](../docs/5-governanca.md).
- [POC 1](../poc/1-api-de-pedidos/evidencia.md): o gateway devolve `401`, `403` e `429` antes de chegar à API, e o mesmo `correlation_id` aparece no log do gateway e da API.
- [`politicas.yaml`](../poc/1-api-de-pedidos/gateway/politicas.yaml) e [`kong.yml`](../poc/1-api-de-pedidos/gateway/kong.yml): o primeiro é executado e o segundo ilustra uma configuração parcial de referência.
- O gateway da POC não sobe sem a variável de ambiente com o segredo, o que mostra o segredo fora do código.

## Revisão

Reavaliar se:

- o número de serviços passar de 15, ou se o modelo de execução mudar para Kubernetes (sinal a favor de *service mesh* para mTLS e políticas entre serviços);
- a latência adicionada pelo gateway passar de 20 ms no p95;
- algum time precisar de uma política que o gateway não consegue aplicar sem conhecer regra de negócio.
