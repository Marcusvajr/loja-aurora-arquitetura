"""Prazo, nova tentativa com recuo exponencial e disjuntor para chamadas síncronas."""
from __future__ import annotations

import time
from concurrent.futures import ThreadPoolExecutor, TimeoutError as PrazoFuturo
from typing import Callable, TypeVar

from fechamento.logs import registrar

T = TypeVar("T")
_executor = ThreadPoolExecutor(max_workers=8)


class FalhaTransitoria(Exception):
    """Erro que vale a pena tentar de novo (rede, 503, prazo esgotado)."""


class PrazoEsgotado(FalhaTransitoria):
    pass


class RecusaDeNegocio(Exception):
    """O serviço respondeu, mas rejeitou a operação por uma regra de negócio."""


class DisjuntorAberto(Exception):
    pass


def com_prazo(funcao: Callable[[], T], segundos: float) -> T:
    futuro = _executor.submit(funcao)
    try:
        return futuro.result(timeout=segundos)
    except PrazoFuturo as e:
        raise PrazoEsgotado(f"prazo de {segundos}s esgotado") from e


def com_novas_tentativas(funcao: Callable[[], T], tentativas: int = 3, recuo_inicial: float = 0.05, nome: str = "") -> T:
    for n in range(1, tentativas + 1):
        try:
            return funcao()
        except FalhaTransitoria as e:
            if n == tentativas:
                raise
            espera = recuo_inicial * (2 ** (n - 1))
            registrar("resiliencia", "nova_tentativa", chamada=nome, tentativa=n, erro=str(e), espera_s=espera)
            time.sleep(espera)
    raise AssertionError("inalcançável")


class Disjuntor:
    """fechado -> (falhas >= limite) -> aberto -> (tempo) -> meio_aberto -> sucesso: fechado / falha: aberto."""

    def __init__(self, nome: str, limite_falhas: int = 3, tempo_aberto_s: float = 2.0):
        self.nome, self.limite_falhas, self.tempo_aberto_s = nome, limite_falhas, tempo_aberto_s
        self.estado = "fechado"
        self.falhas = 0
        self.aberto_em = 0.0

    def chamar(self, funcao: Callable[[], T]) -> T:
        if self.estado == "aberto":
            if time.monotonic() - self.aberto_em >= self.tempo_aberto_s:
                self._mudar("meio_aberto")
            else:
                raise DisjuntorAberto(f"disjuntor {self.nome} aberto")
        try:
            resultado = funcao()
        except RecusaDeNegocio:
            self._registrar_resposta()
            raise
        except FalhaTransitoria:
            self.falhas += 1
            if self.estado == "meio_aberto" or self.falhas >= self.limite_falhas:
                self.aberto_em = time.monotonic()
                self._mudar("aberto")
            raise
        self._registrar_resposta()
        return resultado

    def _registrar_resposta(self) -> None:
        self.falhas = 0
        if self.estado != "fechado":
            self._mudar("fechado")

    def _mudar(self, novo: str) -> None:
        registrar("resiliencia", "disjuntor", nome=self.nome, de=self.estado, para=novo, falhas=self.falhas)
        self.estado = novo
