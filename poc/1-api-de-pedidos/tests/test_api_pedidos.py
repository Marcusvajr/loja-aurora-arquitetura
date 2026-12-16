from concurrent.futures import ThreadPoolExecutor
import uuid

import pytest
from fastapi.testclient import TestClient
from jsonschema import ValidationError

from pedidos.api.app import criar_app
from pedidos.dominio.pedido import ItemPedido, Pedido, RegraDePedidoViolada
from tests.contrato import validar
from decimal import Decimal

CORPO = {"cliente_id": "CLI-1001", "canal": "app",
         "itens": [{"sku": "LIQ-0001", "quantidade": 1, "preco_unitario": "349.90"},
                   {"sku": "PAN-0420", "quantidade": 2, "preco_unitario": "89.90"}]}


@pytest.fixture
def cliente():
    return TestClient(criar_app(), headers={"X-Cliente-Id": CORPO["cliente_id"]})


# ---------- domínio ----------
def test_dominio_recusa_pedido_vazio():
    with pytest.raises(RegraDePedidoViolada) as e:
        Pedido.criar("CLI-1", [], "site")
    assert e.value.codigo == "PEDIDO_SEM_ITENS"


def test_dominio_calcula_total():
    p = Pedido.criar("CLI-1", [ItemPedido("A-1", 2, Decimal("10.50")), ItemPedido("B-2", 1, Decimal("1.00"))], "site")
    assert p.valor_total == Decimal("22.00")


# ---------- contrato ----------
def test_criacao_cumpre_contrato(cliente):
    r = cliente.post("/v1/pedidos", json=CORPO, headers={"Idempotency-Key": str(uuid.uuid4())})
    assert r.status_code == 201
    validar("Pedido", r.json())
    assert r.headers["Location"] == f"/v1/pedidos/{r.json()['id']}"


def test_erro_cumpre_contrato(cliente):
    r = cliente.post("/v1/pedidos", json={**CORPO, "itens": []}, headers={"Idempotency-Key": str(uuid.uuid4())})
    assert r.status_code == 422
    assert r.headers["content-type"] == "application/problem+json"
    validar("Problema", r.json())
    assert r.json()["codigo"] == "PEDIDO_SEM_ITENS"


def test_validador_de_contrato_detecta_campo_renomeado():
    """Mostra que o teste pegaria o incidente I5 (campo renomeado)."""
    resposta_quebrada = {"id": "PED-0123456789", "cliente_id": "C", "canal": "app", "status": "recebido",
                         "itens": [], "valor_total": "1.00", "criado_em": "2026-12-15T00:00:00Z"}
    with pytest.raises(ValidationError):
        validar("Pedido", resposta_quebrada)


# ---------- idempotência ----------
def test_mesma_chave_mesmo_pedido(cliente):
    chave = str(uuid.uuid4())
    r1 = cliente.post("/v1/pedidos", json=CORPO, headers={"Idempotency-Key": chave})
    r2 = cliente.post("/v1/pedidos", json=CORPO, headers={"Idempotency-Key": chave})
    assert (r1.status_code, r2.status_code) == (201, 200)
    assert r1.json()["id"] == r2.json()["id"]
    assert r2.headers["Idempotent-Replayed"] == "true"
    assert cliente.app.state.repositorio.contar() == 1


def test_mesma_chave_corpo_diferente_409(cliente):
    chave = str(uuid.uuid4())
    cliente.post("/v1/pedidos", json=CORPO, headers={"Idempotency-Key": chave})
    r = cliente.post("/v1/pedidos", json={**CORPO, "canal": "site"}, headers={"Idempotency-Key": chave})
    assert r.status_code == 409


def test_sem_chave_400(cliente):
    assert cliente.post("/v1/pedidos", json=CORPO).status_code == 400


def test_dez_cliques_concorrentes_geram_um_pedido(cliente):
    chave = str(uuid.uuid4())
    with ThreadPoolExecutor(max_workers=10) as ex:
        respostas = list(ex.map(lambda _: cliente.post("/v1/pedidos", json=CORPO, headers={"Idempotency-Key": chave}), range(10)))
    assert len({r.json()["id"] for r in respostas}) == 1
    assert sorted(r.status_code for r in respostas) == [200] * 9 + [201]
    assert cliente.app.state.repositorio.contar() == 1


# ---------- correlação ----------
def test_correlacao_propagada(cliente):
    r = cliente.get("/v1/pedidos/PED-0000000000", headers={"X-Correlation-ID": "abc-123"})
    assert r.status_code == 404
    assert r.headers["X-Correlation-ID"] == "abc-123"
    assert r.json()["correlation_id"] == "abc-123"


def test_pedido_so_do_titular_ou_atendimento(cliente):
    chave = str(uuid.uuid4())
    rota = cliente.post("/v1/pedidos", json=CORPO, headers={"Idempotency-Key": chave}).headers["Location"]
    outro = {"X-Cliente-Id": "CLI-2", "Idempotency-Key": chave}
    assert cliente.get(rota).status_code == 200
    for resposta in (cliente.get(rota, headers=outro), cliente.post("/v1/pedidos", json=CORPO, headers=outro)):
        validar("Problema", resposta.json())
        assert resposta.status_code == 403 and resposta.json()["codigo"] == "PEDIDO_DE_OUTRO_CLIENTE"
    assert cliente.get(rota, headers={**outro, "X-Atendimento": "1"}).status_code == 200
    novo = cliente.post("/v1/pedidos", json={**CORPO, "cliente_id": "CLI-2"}, headers=outro)
    assert novo.status_code == 201 and novo.headers["Location"] != rota


@pytest.mark.parametrize("chave", ["curta", "x" * 65])
def test_tamanho_da_chave(cliente, chave):
    r = cliente.post("/v1/pedidos", json=CORPO, headers={"Idempotency-Key": chave})
    assert r.status_code == 400 and r.json()["codigo"] == "IDEMPOTENCY_KEY_INVALIDA"


def test_entrada_respeita_esquema(cliente):
    for corpo in ({**CORPO, "extra": 1}, {**CORPO, "itens": [{**CORPO["itens"][0], "quantidade": True}]}):
        r = cliente.post("/v1/pedidos", json=corpo, headers={"Idempotency-Key": str(uuid.uuid4())})
        assert r.status_code == 422
        validar("Problema", r.json())
    assert cliente.get("/v1/pedidos/invalido").status_code == 400


def test_gateway_exige_token_escopo_e_limita_por_conta(monkeypatch):
    import secrets
    import time
    import jwt
    segredo = secrets.token_hex(32)
    monkeypatch.setenv("GATEWAY_JWT_SECRET", segredo)
    from gateway import app as gateway

    monkeypatch.setattr(gateway, "SEGREDO", segredo)
    monkeypatch.setattr(gateway, "cliente_http", TestClient(criar_app()))
    monkeypatch.setattr(gateway, "limite", gateway.LimiteJanelaFixa(2, 60))
    with TestClient(gateway.app) as gw:
        def cabecalhos(sub, scope, exp=60):
            claims = {"aud": "api-pedidos", "sub": sub, "scope": scope, "exp": int(time.time()) + exp}
            token = jwt.encode(claims, segredo, algorithm="HS256")
            return {"Authorization": f"Bearer {token}", "Idempotency-Key": "clique-1",
                    "X-Cliente-Id": "CLI-1001", "X-Atendimento": "1", "X-Correlation-ID": "teste-gateway"}

        url = "/v1/pedidos"
        leitura = cabecalhos("CLI-2", "pedidos:leitura")
        titular = cabecalhos("CLI-1001", "pedidos:leitura pedidos:escrita")
        assert gw.post(url, json=CORPO).status_code == 401
        assert gw.post(url, json=CORPO, headers=cabecalhos("X", "pedidos:escrita", -60)).status_code == 401
        assert gw.post(url, json=CORPO, headers=leitura).status_code == 403
        criado = gw.post(url, json=CORPO, headers=titular)
        assert criado.status_code == 201 and criado.headers["X-Correlation-ID"] == "teste-gateway"
        rota = criado.headers["Location"]
        assert gw.get(rota, headers=leitura).status_code == 403
        assert gw.get(rota, headers=cabecalhos("atendente", "pedidos:leitura pedidos:atendimento")).status_code == 200
        assert gw.get(rota, headers=titular).status_code == 200
        r = gw.get(rota, headers=titular)
        assert r.status_code == 429 and int(r.headers["Retry-After"]) > 0
        validar("Problema", r.json())


class _UpstreamSemResposta:
    """Cliente HTTP falso: simula a API de Pedidos estourando o prazo de 2 s do gateway."""

    def __init__(self, httpx):
        self.httpx, self.chamadas = httpx, 0

    def request(self, metodo, caminho, **_):
        self.chamadas += 1
        raise self.httpx.ReadTimeout("prazo esgotado", request=self.httpx.Request(metodo, "http://pedidos" + caminho))


@pytest.mark.parametrize("metodo, caminho", [("POST", "/v1/pedidos"), ("GET", "/v1/pedidos/PED-0000000001")])
def test_gateway_responde_504_quando_api_nao_responde(monkeypatch, metodo, caminho):
    import secrets
    import time
    import jwt
    from tests.contrato import ESPEC
    segredo = secrets.token_hex(32)
    monkeypatch.setenv("GATEWAY_JWT_SECRET", segredo)
    from gateway import app as gateway

    upstream = _UpstreamSemResposta(gateway.httpx)
    monkeypatch.setattr(gateway, "SEGREDO", segredo)
    monkeypatch.setattr(gateway, "cliente_http", upstream)
    monkeypatch.setattr(gateway, "limite", gateway.LimiteJanelaFixa(10, 60))
    claims = {"aud": "api-pedidos", "sub": "CLI-1001", "scope": "pedidos:leitura pedidos:escrita",
              "exp": int(time.time()) + 60}
    cabecalhos = {"Authorization": f"Bearer {jwt.encode(claims, segredo, algorithm='HS256')}",
                  "Idempotency-Key": "clique-timeout-1", "X-Correlation-ID": "consulta-pedido-01"}

    with TestClient(gateway.app) as gw:
        r = gw.request(metodo, caminho, json=CORPO if metodo == "POST" else None, headers=cabecalhos)

    assert upstream.chamadas == 1
    assert r.status_code == 504
    assert r.headers["content-type"] == "application/problem+json"
    assert r.headers["X-Correlation-ID"] == "consulta-pedido-01"
    validar("Problema", r.json())
    exemplo = ESPEC["components"]["responses"]["TempoEsgotado"]["content"]["application/problem+json"]["example"]
    assert r.json() == exemplo
    operacao = ESPEC["paths"]["/v1/pedidos" if metodo == "POST" else "/v1/pedidos/{pedido_id}"][metodo.lower()]
    assert operacao["responses"]["504"] == {"$ref": "#/components/responses/TempoEsgotado"}
