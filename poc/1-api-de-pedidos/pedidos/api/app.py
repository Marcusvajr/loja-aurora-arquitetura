"""Camada de apresentação: adaptador HTTP da API de Pedidos (FastAPI).

A rota só traduz HTTP <-> caso de uso. A regra de pedido fica em pedidos/dominio.
"""
from __future__ import annotations

import json
import logging
import os
import re
import sys
import uuid
from typing import Literal

from fastapi import FastAPI, Header, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, ConfigDict

from pedidos.aplicacao.criar_pedido import ChaveReutilizadaComOutroCorpo, CriarPedido
from pedidos.dominio.pedido import Pedido, RegraDePedidoViolada
from pedidos.infra.repositorio import RepositorioPedidos

# ---------- log estruturado com correlação ----------
log = logging.getLogger("api-pedidos")
if not log.handlers:
    h = logging.StreamHandler(sys.stdout)
    h.setFormatter(logging.Formatter("%(message)s"))
    log.addHandler(h)
    log.setLevel(logging.INFO)
    log.propagate = False


def registrar(evento: str, correlation_id: str, **campos) -> None:
    log.info(json.dumps({"servico": "api-pedidos", "evento": evento, "correlation_id": correlation_id, **campos}, ensure_ascii=False))


# ---------- modelos de entrada (espelham o openapi.yaml) ----------
class ItemEntrada(BaseModel):
    sku: str = Field(pattern=r"^[A-Z0-9-]{3,30}$")
    quantidade: int = Field(strict=True)
    preco_unitario: str = Field(pattern=r"^\d+\.\d{2}$")


class NovoPedido(BaseModel):
    model_config = ConfigDict(extra="forbid")
    cliente_id: str = Field(min_length=1, max_length=40)
    canal: Literal["site", "app", "marketplace"]
    itens: list[ItemEntrada]


def representar(p: Pedido) -> dict:
    return {
        "id": p.id,
        "cliente_id": p.cliente_id,
        "canal": p.canal,
        "situacao": p.situacao.value,
        "itens": [{"sku": i.sku, "quantidade": i.quantidade, "preco_unitario": f"{i.preco_unitario:.2f}"} for i in p.itens],
        "valor_total": f"{p.valor_total:.2f}",
        "criado_em": p.criado_em.isoformat(),
    }


def problema(status: int, codigo: str, titulo: str, detalhe: str, cid: str) -> JSONResponse:
    return JSONResponse(
        status_code=status,
        media_type="application/problem+json",
        headers={"X-Correlation-ID": cid},
        content={
            "type": f"https://loja-aurora.example/erros/{codigo.lower().replace('_', '-')}",
            "title": titulo,
            "status": status,
            "detail": detalhe,
            "codigo": codigo,
            "correlation_id": cid,
        },
    )


def criar_app(repositorio: RepositorioPedidos | None = None) -> FastAPI:
    repositorio = repositorio or RepositorioPedidos(os.getenv("PEDIDOS_DB", ":memory:"))
    criar_pedido = CriarPedido(repositorio)
    app = FastAPI(title="API de Pedidos - Loja Aurora", version="1.0.0")

    @app.middleware("http")
    async def correlacao(request: Request, call_next):
        cid = request.headers.get("X-Correlation-ID") or str(uuid.uuid4())
        request.state.cid = cid
        resposta = await call_next(request)
        resposta.headers["X-Correlation-ID"] = cid
        registrar("http", cid, metodo=request.method, caminho=request.url.path, status=resposta.status_code)
        return resposta

    @app.exception_handler(RequestValidationError)
    async def corpo_invalido(request: Request, exc: RequestValidationError):
        campos = ", ".join(".".join(str(x) for x in e["loc"][1:]) for e in exc.errors())
        return problema(422, "CORPO_INVALIDO", "Corpo da requisição inválido", f"Campos inválidos: {campos}", request.state.cid)

    def acesso_negado(cid: str):
        return problema(403, "PEDIDO_DE_OUTRO_CLIENTE", "Acesso negado",
                        "A identidade autenticada não corresponde ao cliente do pedido.", cid)

    @app.get("/health/ready")
    def pronto():
        return {"status": "pronto"}

    @app.post("/v1/pedidos")
    def criar(request: Request, novo: NovoPedido, idempotency_key: str | None = Header(default=None)):
        cid = request.state.cid
        if request.headers.get("X-Cliente-Id") != novo.cliente_id:
            return acesso_negado(cid)
        if not idempotency_key:
            return problema(400, "IDEMPOTENCY_KEY_AUSENTE", "Cabeçalho obrigatório ausente",
                            "Envie o cabeçalho Idempotency-Key com um UUID por tentativa de compra.", cid)
        if not 8 <= len(idempotency_key) <= 64:
            return problema(400, "IDEMPOTENCY_KEY_INVALIDA", "Chave inválida",
                            "Envie uma chave de 8 a 64 caracteres.", cid)
        try:
            resultado = criar_pedido.executar(
                chave_idempotencia=idempotency_key, cliente_id=novo.cliente_id, canal=novo.canal,
                itens=[i.model_dump() for i in novo.itens],
            )
        except ChaveReutilizadaComOutroCorpo:
            return problema(409, "IDEMPOTENCY_KEY_REUTILIZADA", "Chave de idempotência já usada",
                            "A mesma Idempotency-Key foi enviada com um corpo diferente.", cid)
        except RegraDePedidoViolada as e:
            return problema(422, e.codigo, "Regra de pedido violada", e.mensagem, cid)

        corpo = representar(resultado.pedido)
        if resultado.repetido:
            registrar("pedido_repetido", cid, pedido_id=resultado.pedido.id)
            return JSONResponse(status_code=200, content=corpo, headers={"Idempotent-Replayed": "true", "Location": f"/v1/pedidos/{corpo['id']}"})
        registrar("pedido_criado", cid, pedido_id=resultado.pedido.id, valor_total=corpo["valor_total"])
        return JSONResponse(status_code=201, content=corpo, headers={"Location": f"/v1/pedidos/{corpo['id']}"})

    @app.get("/v1/pedidos/{pedido_id}")
    def obter(request: Request, pedido_id: str):
        if not re.fullmatch(r"PED-[A-F0-9]{10}", pedido_id):
            return problema(400, "PEDIDO_ID_INVALIDO", "Identificador inválido",
                            "Use o identificador retornado na criação.", request.state.cid)
        pedido = repositorio.obter(pedido_id)
        if not pedido:
            return problema(404, "PEDIDO_NAO_ENCONTRADO", "Pedido não encontrado", f"Não existe pedido {pedido_id}.", request.state.cid)
        if request.headers.get("X-Cliente-Id") != pedido.cliente_id and request.headers.get("X-Atendimento") != "1":
            return acesso_negado(request.state.cid)
        return representar(pedido)

    app.state.repositorio = repositorio
    return app


app = criar_app()
