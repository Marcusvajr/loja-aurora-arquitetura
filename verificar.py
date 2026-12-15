"""Executa os testes e as demonstrações em processos independentes, a partir da raiz."""
import os
import subprocess
import sys
from pathlib import Path


def executar(pasta, *args):
    print(f"\n[{pasta.name}] python {' '.join(args)}", flush=True)
    subprocess.run([sys.executable, *args], cwd=pasta, check=True,
                   env={**os.environ, "PYTHONUTF8": "1"})


if __name__ == "__main__":
    for pasta in sorted((Path(__file__).parent / "poc").glob("[123]-*")):
        if pasta.name.startswith("1-"):
            executar(pasta, "validar_contrato.py")
        executar(pasta, "-m", "pytest", "-v", "--no-header")
        executar(pasta, "demo.py")
    executar(Path(__file__).parent, "fluxo_integrado.py")
