"""Ensaio local do clique à nota. Requer as dependências das POCs 1 e 2."""
import os
import secrets
import sys
import time
import uuid
from pathlib import Path
from unittest.mock import patch

import jwt
from fastapi.testclient import TestClient
from moto import mock_aws

RAIZ = Path(__file__).resolve().parent
sys.path[:0] = [str(RAIZ / "poc" / nome) for nome in ("1-api-de-pedidos", "2-fechamento-de-pedido")]


def demonstrar():
    from fechamento.montagem import montar
    from gateway import app as gateway
    from pedidos.api.app import criar_app

    dados = {"cliente_id": "CLI-1001", "canal": "app",
             "itens": [{"sku": "LIQ-0001", "quantidade": 1, "preco_unitario": "349.90"}]}
    token = jwt.encode({"sub": dados["cliente_id"], "aud": "api-pedidos", "scope": "pedidos:escrita",
                        "exp": int(time.time()) + 300}, gateway.SEGREDO, algorithm="HS256")
    headers = {"Authorization": f"Bearer {token}", "Idempotency-Key": str(uuid.uuid4()),
               "X-Correlation-ID": "aurora-integracao"}
    sistema = montar()
    with TestClient(criar_app()) as api, patch.object(gateway, "cliente_http", api), TestClient(gateway.app) as gw:
        respostas = [gw.post("/v1/pedidos", headers=headers, json=dados) for _ in range(2)]
        assert [r.status_code for r in respostas] == [201, 200]
        assert respostas[0].json() == respostas[1].json()
        assert api.app.state.repositorio.contar() == 1

    # Adaptador de demonstração. A POC 2 tem banco próprio e recebe apenas a criação.
    criacao = respostas[0]
    pedido = criacao.json()
    pid = pedido["id"]
    entrada = {**pedido, "pedido_id": pid, "correlation_id": criacao.headers["X-Correlation-ID"],
               "endereco_entrega": {"cep": "30130-000", "cidade": "Belo Horizonte", "uf": "MG"}}
    estado = sistema.saga.executar(entrada)
    assert estado == "confirmado" and sistema.pagamento.chamadas == 1
    publicacoes = sistema.relay.publicar_pendentes(falhar_antes_de_marcar=True)
    assert publicacoes == 1 and len(sistema.banco.pendentes_outbox()) == 1
    publicacoes += sistema.relay.publicar_pendentes()
    assert publicacoes == 2 and not sistema.banco.pendentes_outbox()
    sistema.fiscal.processar_fila()
    sistema.notificacao.processar_fila()
    notas = sistema.fiscal.notas(pid)
    assert len(notas) == 1 and notas[0][2] == pedido["valor_total"]
    assert sistema.notificacao.enviadas() == [(pid, "push")]
    print(f"{pid} | 2 cliques | 1 autorização | {publicacoes} publicações | 1 nota de R$ {notas[0][2]} | 1 aviso")


if __name__ == "__main__":
    with patch.dict(os.environ, GATEWAY_JWT_SECRET=secrets.token_hex(32), PEDIDOS_DB=":memory:"), mock_aws():
        demonstrar()
