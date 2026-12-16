"""Valida o docs/openapi.yaml contra a especificação OpenAPI 3.1."""
from pathlib import Path

from openapi_spec_validator import validate
from openapi_spec_validator.readers import read_from_filename

caminho = Path(__file__).resolve().parents[2] / "docs" / "openapi.yaml"
espec, _ = read_from_filename(str(caminho))
validate(espec)
print(f"{caminho.name}: válido (OpenAPI {espec['openapi']}, {len(espec['paths'])} caminhos, "
      f"{sum(len(v) for v in espec['paths'].values())} operações)")
