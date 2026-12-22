"""Confere os pré-requisitos antes de rodar o protótipo.

Uso: py verificar_ambiente.py   (Windows)   ·   python3 verificar_ambiente.py   (Mac/Linux)
"""
from __future__ import annotations

import importlib
import subprocess
import sys

OK, FALHA, AVISO = "[OK]   ", "[FALHA]", "[AVISO]"
problemas = 0


def linha(status: str, texto: str) -> None:
    print(f"{status} {texto}")


# 1. Python
v = sys.version_info
if v >= (3, 10):
    linha(OK, f"Python {v.major}.{v.minor}")
else:
    linha(FALHA, f"Python {v.major}.{v.minor}: é preciso 3.10 ou mais novo (python.org/downloads)")
    problemas += 1

# 2. Bibliotecas
for mod, pacote, obrigatorio in (
    ("pdfplumber", "pdfplumber", True), ("openpyxl", "openpyxl", True),
    ("numpy", "numpy", True), ("PIL", "pillow", True),
    ("anthropic", "anthropic", False), ("pydantic", "pydantic", False),
):
    try:
        importlib.import_module(mod)
        linha(OK, f"biblioteca {pacote}")
    except ImportError:
        if obrigatorio:
            linha(FALHA, f"biblioteca {pacote} ausente: rode  py -m pip install -r requirements.txt")
            problemas += 1
        else:
            linha(AVISO, f"biblioteca {pacote} ausente (só necessária para o modo IA)")

# 3. Tesseract + português
try:
    from extrator_local import _tesseract

    exe = _tesseract()
except Exception:  # bibliotecas ausentes já foram apontadas acima
    exe = None
if not exe:
    linha(AVISO, "Tesseract não encontrado: a página escaneada (pág. 5) ficará como 'não lida'.")
    print("         Instale pelo github.com/UB-Mannheim/tesseract/wiki marcando 'Portuguese',")
    print("         ou informe o caminho:  set TESSERACT_CMD=C:\\caminho\\tesseract.exe")
else:
    r = subprocess.run([exe, "--list-langs"], capture_output=True, text=True, encoding="utf-8")
    idiomas = (r.stdout + r.stderr).split()
    if "por" in idiomas:
        linha(OK, f"Tesseract com português: {exe}")
    else:
        linha(AVISO, f"Tesseract encontrado em {exe}, mas sem o idioma português.")
        print("         Reinstale marcando 'Portuguese' em 'Additional language data'.")

# 4. Credencial da IA (opcional)
import os

if os.environ.get("ANTHROPIC_API_KEY"):
    linha(OK, "ANTHROPIC_API_KEY definida (modo IA disponível)")
else:
    linha(AVISO, "sem ANTHROPIC_API_KEY: o modo IA não roda; o exemplo funciona sem ela")

print()
print("Pronto para rodar:  py extrair_precos.py entrada\\tabela_exemplo.pdf" if problemas == 0
      else f"{problemas} problema(s) obrigatório(s) acima. Corrija e rode de novo.")
sys.exit(1 if problemas else 0)
