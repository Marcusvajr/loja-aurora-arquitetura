"""Gateway de API da POC 1.

Políticas transversais aplicadas antes da API de Pedidos:
  1. Identidade: token JWT válido (senão 401)
  2. Autorização por escopo (senão 403)
  3. Limite de tráfego por cliente (senão 429)
  4. Correlação: gera ou propaga X-Correlation-ID e registra log estruturado
A regra de negócio do pedido NÃO fica aqui. Em produção o papel é do Kong (ver kong.yml).
"""
from __future__ import annotations

import json
import logging
import os
import sys
import threading
import time
import uuid
from pathlib import Path
from urllib.parse import urlsplit

import httpx2 as httpx
import jwt
import yaml
from fastapi import FastAPI, Request
from starlette.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse, Response

POLITICAS = yaml.safe_load((Path(__file__).parent / "politicas.yaml").read_text(encoding="utf-8"))
SEGREDO = os.environ.get("GATEWAY_JWT_SECRET")  # segredo fora do código (12 fatores, fator III)
if not SEGREDO:
    raise SystemExit("Defina a variável de ambiente GATEWAY_JWT_SECRET")
UPSTREAM = os.environ.get("PEDIDOS_UPSTREAM", POLITICAS["upstream"])

log = logging.getLogger("gateway")
if not log.handlers:
    h = logging.StreamHandler(sys.stdout)
    h.setFormatter(logging.Formatter("%(message)s"))
    log.addHandler(h)
    log.setLevel(logging.INFO)
    log.propagate = False


def registrar(evento: str, cid: str, **campos) -> None:
    log.info(json.dumps({"servico": "gateway", "evento": evento, "correlation_id": cid, **campos}, ensure_ascii=False))


class LimiteJanelaFixa:
    def __init__(self, requisicoes: int, janela: int):
        self.requisicoes, self.janela = requisicoes, janela
        self._contagem: dict[str, tuple[float, int]] = {}
        self._trava = threading.Lock()

    def permitir(self, cliente: str) -> tuple[bool, int]:
        with self._trava:
            agora = time.monotonic()
            fim, n = self._contagem.get(cliente, (0, 0))
            if agora >= fim:
                fim, n = agora + self.janela, 0
            self._contagem[cliente] = (fim, n + 1)
            restante = self.requisicoes - n - 1
        return restante >= 0, max(restante, 0)


limite = LimiteJanelaFixa(POLITICAS["limite_de_trafego"]["requisicoes"], POLITICAS["limite_de_trafego"]["janela_segundos"])
app = FastAPI(title="Gateway - Loja Aurora")
# A POC local funciona mesmo em máquinas que definem um proxy SOCKS global.
local = urlsplit(UPSTREAM).hostname in {"127.0.0.1", "localhost", "::1"}
cliente_http = httpx.Client(base_url=UPSTREAM, timeout=2.0, trust_env=not local)


def escopo_exigido(metodo: str, caminho: str) -> str | None:
    for rota in POLITICAS["rotas"]:
        if rota["metodo"] == metodo and (caminho == rota["caminho"] or (rota["caminho"].endswith("/") and caminho.startswith(rota["caminho"]))):
            return rota["escopo"]
    return None


def negar(status: int, codigo: str, detalhe: str, cid: str, extra: dict | None = None) -> JSONResponse:
    registrar("negado", cid, status=status, codigo=codigo)
    return JSONResponse(
        status_code=status, media_type="application/problem+json",
        headers={"X-Correlation-ID": cid, **(extra or {})},
        content={"type": f"https://loja-aurora.example/erros/{codigo.lower().replace('_', '-')}", "title": codigo,
                 "status": status, "detail": detalhe, "codigo": codigo, "correlation_id": cid},
    )


@app.api_route("/{caminho:path}", methods=["GET", "POST"])
async def encaminhar(caminho: str, request: Request):
    cid = request.headers.get("X-Correlation-ID") or str(uuid.uuid4())
    caminho = "/" + caminho
    escopo = escopo_exigido(request.method, caminho)
    if escopo is None:
        return negar(404, "ROTA_NAO_PUBLICADA", "Rota não publicada no gateway.", cid)

    autorizacao = request.headers.get("Authorization", "")
    if not autorizacao.startswith("Bearer "):
        return negar(401, "TOKEN_AUSENTE", "Envie Authorization: Bearer <token>.", cid, {"WWW-Authenticate": "Bearer"})
    try:
        claims = jwt.decode(autorizacao[7:], SEGREDO, algorithms=["HS256"], audience="api-pedidos",
                            options={"require": ["exp", "sub", "scope"]})
        if not claims["sub"] or not isinstance(claims["scope"], str):
            raise jwt.InvalidTokenError()
    except jwt.PyJWTError as e:
        return negar(401, "TOKEN_INVALIDO", f"Token rejeitado: {type(e).__name__}.", cid, {"WWW-Authenticate": "Bearer"})

    if escopo not in claims.get("scope", "").split():
        return negar(403, "ESCOPO_INSUFICIENTE", f"O token não tem o escopo {escopo}.", cid)

    permitido, restante = limite.permitir(claims["sub"])
    if not permitido:
        return negar(429, "LIMITE_EXCEDIDO", "Limite de requisições do cliente excedido.", cid,
                     {"Retry-After": str(POLITICAS["limite_de_trafego"]["janela_segundos"])})

    cabecalhos = {k: v for k, v in request.headers.items() if k.lower() in ("content-type", "idempotency-key")}
    cabecalhos["X-Correlation-ID"] = cid
    cabecalhos["X-Cliente-Id"] = claims["sub"]
    if "pedidos:atendimento" in claims["scope"].split() and request.method == "GET":
        cabecalhos["X-Atendimento"] = "1"
    inicio = time.perf_counter()
    try:
        resp = await run_in_threadpool(cliente_http.request, request.method, caminho,
                                       content=await request.body(), headers=cabecalhos)
    except httpx.TimeoutException:
        return negar(504, "UPSTREAM_INDISPONIVEL", "A API de Pedidos não respondeu no prazo.", cid)
    except httpx.HTTPError:
        return negar(502, "FALHA_COMUNICACAO_PEDIDOS", "Falha na comunicação com a API de Pedidos.", cid)
    registrar("encaminhado", cid, metodo=request.method, caminho=caminho,
              status=resp.status_code, latencia_ms=round((time.perf_counter() - inicio) * 1000, 1))
    repassar = {k: v for k, v in resp.headers.items() if k.lower() in ("content-type", "location", "idempotent-replayed", "x-correlation-id")}
    repassar["X-RateLimit-Remaining"] = str(restante)
    return Response(content=resp.content, status_code=resp.status_code, headers=repassar)
