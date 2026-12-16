"""Simula o provedor de identidade: emite um JWT de teste com os escopos pedidos.

Uso: python -m gateway.emitir_token <cliente> "<escopos>"
"""
import os
import sys
import time

import jwt

segredo = os.environ["GATEWAY_JWT_SECRET"]
cliente = sys.argv[1] if len(sys.argv) > 1 else "app-movel"
escopos = sys.argv[2] if len(sys.argv) > 2 else "pedidos:leitura pedidos:escrita"
agora = int(time.time())
print(jwt.encode({"sub": cliente, "scope": escopos, "aud": "api-pedidos", "iat": agora, "exp": agora + 3600}, segredo, algorithm="HS256"))
