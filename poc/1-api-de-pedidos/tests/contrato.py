"""Validação de respostas contra os schemas do docs/openapi.yaml."""
from pathlib import Path

import yaml
from jsonschema import Draft202012Validator, FormatChecker
from referencing import Registry, Resource
from referencing.jsonschema import DRAFT202012

CAMINHO = Path(__file__).resolve().parents[3] / "docs" / "openapi.yaml"
ESPEC = yaml.safe_load(CAMINHO.read_text(encoding="utf-8"))
_registro = Registry().with_resource("openapi", Resource.from_contents(ESPEC, default_specification=DRAFT202012))


def validar(schema: str, dados: dict) -> None:
    """Levanta jsonschema.ValidationError se `dados` não cumprir o schema do contrato."""
    Draft202012Validator({"$ref": f"openapi#/components/schemas/{schema}"}, registry=_registro, format_checker=FormatChecker()).validate(dados)
