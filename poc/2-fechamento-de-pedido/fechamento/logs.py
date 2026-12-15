import json
import logging
import sys

_log = logging.getLogger("fechamento")
if not _log.handlers:
    _h = logging.StreamHandler(sys.stdout)
    _h.setFormatter(logging.Formatter("%(message)s"))
    _log.addHandler(_h)
    _log.setLevel(logging.INFO)
    _log.propagate = False


def registrar(servico: str, evento: str, **campos) -> None:
    _log.info(json.dumps({"servico": servico, "evento": evento, **campos}, ensure_ascii=False))
