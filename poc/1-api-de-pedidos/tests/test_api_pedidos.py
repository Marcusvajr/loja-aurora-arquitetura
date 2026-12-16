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
    return TestClient(criar_app())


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
    r = cliente.post("/v1/pedidos", json={**CORPO, "cliente_id": "OUTRO"}, headers={"Idempotency-Key": chave})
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
