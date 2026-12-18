"""Demonstração ponta a ponta da POC 1: sobe API e gateway e executa os cenários do evidencia.md."""
import json
import os
import secrets
import subprocess
import sys
import time
import uuid

import httpx2 as httpx

os.environ.update(GATEWAY_JWT_SECRET=secrets.token_hex(32), PEDIDOS_DB=":memory:",
                  PEDIDOS_UPSTREAM="http://127.0.0.1:8001", PYTHONUTF8="1")
AMB = {**os.environ, "PYTHONUNBUFFERED": "1", "PYTHONIOENCODING": "utf-8"}
GW = "http://127.0.0.1:8000"
cliente_local = httpx.Client(trust_env=False)  # somente os dois serviços em 127.0.0.1


def subir(modulo: str, porta: int, log: str):
    arq = open(log, "w", encoding="utf-8")
    return subprocess.Popen([sys.executable, "-m", "uvicorn", modulo, "--port", str(porta), "--log-level", "warning"],
                            env=AMB, stdout=arq, stderr=subprocess.STDOUT)


def esperar(url: str):
    for _ in range(50):
        try:
            cliente_local.get(url, timeout=0.5)
            return
        except httpx.HTTPError:
            time.sleep(0.2)
    raise SystemExit(f"{url} não subiu")


def token(cliente: str, escopos: str) -> str:
    return subprocess.check_output([sys.executable, "-m", "gateway.emitir_token", cliente, escopos], env=AMB, text=True).strip()


def mostrar(titulo: str, r: httpx.Response, cabecalhos=("X-Correlation-ID",)):
    print(f"\n### {titulo}")
    print(f"HTTP {r.status_code}")
    for c in cabecalhos:
        if c in r.headers:
            print(f"{c}: {r.headers[c]}")
    print(json.dumps(r.json(), ensure_ascii=False, indent=2))


CORPO = {"cliente_id": "CLI-1001", "canal": "app",
         "itens": [{"sku": "LIQ-0001", "quantidade": 1, "preco_unitario": "349.90"},
                   {"sku": "PAN-0420", "quantidade": 2, "preco_unitario": "89.90"}]}

api = subir("pedidos.api.app:app", 8001, "api.log")
gw = subir("gateway.app:app", 8000, "gateway.log")
try:
    esperar("http://127.0.0.1:8001/health/ready")
    esperar(GW + "/v1/pedidos")
    t_app = token("CLI-1001", "pedidos:leitura pedidos:escrita")
    t_leitura = token("painel-atendimento", "pedidos:leitura pedidos:atendimento")
    t_outro = token("CLI-1002", "pedidos:leitura")

    mostrar("1. Sem token -> 401", cliente_local.post(GW + "/v1/pedidos", json=CORPO))
    mostrar("2. Token sem escopo pedidos:escrita -> 403",
            cliente_local.post(GW + "/v1/pedidos", json=CORPO, headers={"Authorization": f"Bearer {t_leitura}", "Idempotency-Key": str(uuid.uuid4())}))

    chave = str(uuid.uuid4())
    h = {"Authorization": f"Bearer {t_app}", "Idempotency-Key": chave, "X-Correlation-ID": "demo-clique-duplo-01"}
    r1 = cliente_local.post(GW + "/v1/pedidos", json=CORPO, headers=h)
    mostrar(f"3. Primeiro clique em Finalizar compra (Idempotency-Key {chave}) -> 201", r1, ("X-Correlation-ID", "Location"))
    r2 = cliente_local.post(GW + "/v1/pedidos", json=CORPO, headers=h)
    mostrar("4. Segundo clique com a mesma Idempotency-Key -> 200 com o MESMO pedido", r2, ("X-Correlation-ID", "Idempotent-Replayed"))
    print(f"\nMesmo pedido nas duas respostas? {r1.json()['id'] == r2.json()['id']}")

    mostrar("5. Consulta do pedido com token de leitura -> 200",
            cliente_local.get(GW + f"/v1/pedidos/{r1.json()['id']}", headers={"Authorization": f"Bearer {t_leitura}"}))

    mostrar("6. Regra de domínio violada (quantidade 50) -> 422",
            cliente_local.post(GW + "/v1/pedidos", json={**CORPO, "itens": [{"sku": "LIQ-0001", "quantidade": 50, "preco_unitario": "349.90"}]},
                       headers={"Authorization": f"Bearer {t_app}", "Idempotency-Key": str(uuid.uuid4())}))

    print("\n### 7. Rajada de 7 consultas do cliente (limite de 5 por 10 s)")
    ultimo = None
    for i in range(7):
        r = cliente_local.get(GW + f"/v1/pedidos/{r1.json()['id']}", headers={"Authorization": f"Bearer {t_app}"})
        print(f"requisição {i + 1}: HTTP {r.status_code}  X-RateLimit-Remaining={r.headers.get('X-RateLimit-Remaining', '-')}  Retry-After={r.headers.get('Retry-After', '-')}")
        ultimo = r
    mostrar("Corpo da resposta 429", ultimo)
    outro = cliente_local.get(GW + r1.headers["Location"], headers={"Authorization": f"Bearer {t_outro}",
                                                            "X-Atendimento": "1", "X-Cliente-Id": "CLI-1001"})
    mostrar("Consulta de outra conta com cabeçalhos externos ignorados -> 403", outro)
    assert (r1.status_code, r2.status_code, ultimo.status_code, outro.status_code) == (201, 200, 429, 403)
    assert r1.json()["id"] == r2.json()["id"]
finally:
    cliente_local.close()
    time.sleep(0.3)
    gw.terminate(); api.terminate(); gw.wait(); api.wait()

print("\n### 8. Correlação no log: linhas com correlation_id=demo-clique-duplo-01")
for arquivo in ("gateway.log", "api.log"):
    for linha in open(arquivo, encoding="utf-8"):
        if "demo-clique-duplo-01" in linha:
            print(f"[{arquivo}] {linha.strip()}")
