# ADR-004 — Políticas transversais no gateway declarativo e implantação só pela esteira

**Estado:** aceita

**Data:** 2026-12-14

## Contexto

Site, aplicativo, marketplace, atendimento e coletores do CD acessam serviços com permissões diferentes. O gateway precisa aplicar as políticas de cada canal da mesma forma em todas as réplicas. O enunciado não informa como a equipe implanta hoje. Uma alteração manual divergente entre réplicas é um risco a evitar. Este registro decide onde ficam as políticas transversais e como elas e o código chegam à produção. As regras de negócio, como "este pedido é deste cliente", ficam nos serviços e estão fora deste registro.

## Forças

- **Consistência:** a mesma política tem de valer em todas as réplicas e em todos os serviços.
- **C7 · Rastreabilidade:** toda requisição precisa de um `correlation_id` desde a borda.
- **Segurança:** um serviço não pode ficar exposto porque alguém esqueceu de validar o token.
- **Autonomia dos times:** governança que exige aprovação central para tudo vira gargalo.
- **Operação:** sem time de infraestrutura, a configuração precisa ser simples e reproduzível.

## Alternativas

| Alternativa | Uniformidade | Rastreabilidade da alteração | Custo operacional | Segurança | Autonomia dos times |
| --- | --- | --- | --- | --- | --- |
| Código de cada serviço | Cada time pode implementar uma regra de escopo de maneira diferente. | A investigação precisa comparar versões em vários repositórios. | Cada serviço testa e atualiza os mesmos controles de acesso. | Um serviço pode ser publicado sem validar o token. | Cada time decide sozinho, sem garantia de regra comum. |
| Gateway manual | Centraliza regras, mas uma alteração isolada pode deixar réplicas divergentes. | A equipe depende do registro de auditoria para reconstruir a alteração. | A configuração inicial é rápida. A recuperação exige conferir a configuração ativa. | A validação é única na borda, mas uma alteração manual pode abrir uma rota. | Os times dependem de quem tem acesso ao painel. |
| Gateway declarativo | A esteira compara a versão de cada réplica com a configuração aprovada. | O commit liga a regra ao histórico de revisão e implantação. | Cada mudança exige teste e plano de reversão, pois uma regra incorreta afeta vários canais. | A validação é única na borda, e a revisão mostra cada rota sem política. | Qualquer time propõe a mudança por *pull request*. O time dono do gateway revisa. |
| Service mesh | Os proxies aplicam políticas internas. Os canais externos ainda precisam do gateway. | A análise precisa relacionar regras do plano de controle e versões aplicadas pelos proxies. | A equipe precisa operar e atualizar os proxies e o plano de controle. | O mTLS cobre o tráfego interno. O token do cliente ainda é validado na borda. | Os times dependem de quem opera o plano de controle. |

Concentrar a política no gateway facilita descobrir qual regra estava ativa durante um incidente. O risco de uma configuração atingir todos os canais torna a reversão tão importante quanto a publicação.

## Decisão

Adotar **políticas transversais (token, escopo, limite e correlação) no gateway Kong em modo declarativo**, com a configuração versionada no Git, revisada em *pull request* e aplicada só pela esteira. **Toda implantação, de código ou de configuração, é feita pela esteira** com imagem imutável, e a esteira confere no fim que todas as réplicas estão na mesma versão.

Na **Knight Capital**, uma implantação manual deixou um dos oito servidores com uma versão antiga. Ao reutilizar uma *flag*, a equipe ativou um trecho de código que deveria estar desativado. A tentativa de reversão espalhou a falha. Na Aurora, uma divergência parecida poderia fazer duas réplicas aceitarem escopos diferentes para consultar o mesmo pedido.

Na implantação gradual, a esteira deve conferir quais réplicas estão no grupo de teste e quais continuam na versão estável. Uma divergência fora desses grupos interrompe a promoção. Ao final, todas devem executar a versão aprovada.

A regra de titularidade continua em Pedidos. Mesmo com token válido e permissão de leitura, um cliente não pode consultar o pedido de outra conta. A consulta de terceiros exige também o escopo de atendimento.

## Consequências

- **Positivas:** uma política escrita uma vez vale para todos os serviços; toda mudança de política tem histórico e revisão; todas as réplicas do gateway têm a mesma configuração.
- **Negativas:** o gateway vira ponto crítico e precisa de no mínimo duas réplicas em zonas diferentes. Mudanças de política passam por *pull request* e esteira, o que leva alguns minutos a mais que uma mudança manual.
- **Trabalho adicional:** validação da configuração declarativa do Kong na esteira, testes da configuração do gateway em homologação e chassi com correlação e verificação de dono do recurso.
- **Risco aceito:** uma política errada no gateway afeta todos os serviços ao mesmo tempo. A mitigação é testar em homologação e liberar a configuração nova primeiro para uma réplica.

## Evidências

- [Caso Knight Capital no Módulo 4](https://marco-mendes.github.io/arquitetura-software/modulo-4-governanca/casos-reais/) e [aplicação à Loja Aurora](../docs/5-governanca.md).
- [POC 1](../poc/1-api-de-pedidos/evidencia.md): o gateway devolve `401`, `403` e `429` antes de chegar à API, e o mesmo `correlation_id` aparece no log do gateway e da API.
- [`politicas.yaml`](../poc/1-api-de-pedidos/gateway/politicas.yaml) e [`kong.yml`](../poc/1-api-de-pedidos/gateway/kong.yml): o primeiro é executado e o segundo ilustra uma configuração parcial de referência.
- Os [testes da API](../poc/1-api-de-pedidos/tests/test_api_pedidos.py) cobrem token expirado, escopo insuficiente, consulta por outra conta e o cabeçalho `Retry-After`. A cota da demonstração é de cinco requisições por conta em dez segundos, com contador em memória.
- **Ensaio proposto.** Em homologação, alternar requisições entre duas réplicas do Kong e verificar se ambas usam a mesma cota no Redis. A POC não testa esse contador compartilhado nem a distribuição de certificados.

## Revisão

A equipe deve reavaliar a decisão nestas situações.

- O número de serviços passa de 15 ou a equipe adota Kubernetes, o que justifica comparar o chassi atual com uma malha de serviços.
- O p95 do tempo gasto pelo gateway, descontado o tempo de espera pela API em cada requisição, passa de 20 ms durante o ensaio de C1.
- Uma regra no gateway passa a depender de dados do pedido. Nesse caso, rever a divisão de responsabilidades com o serviço dono do dado.
