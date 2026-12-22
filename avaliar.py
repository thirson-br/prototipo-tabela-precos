"""Compara a planilha gerada com o gabarito conferido à mão.

Uso: python avaliar.py saida/tabela_exemplo_local.xlsx [gabarito.csv]

Mede o que importa para o negócio:
* cobertura: achou todas as linhas da tabela?
* acurácia de preço: o preço final (já com errata e promoção) bate?
* revisão: os itens problemáticos foram para a fila da pessoa? (recall)
* carga de revisão: quantas linhas a pessoa precisa olhar de fato?
"""
from __future__ import annotations

import csv
import sys

from openpyxl import load_workbook


def main() -> None:
    planilha = sys.argv[1]
    gabarito = sys.argv[2] if len(sys.argv) > 2 else "gabarito.csv"

    ws = load_workbook(planilha, read_only=True)["Preços"]
    linhas = list(ws.iter_rows(values_only=True))
    idx = {nome: i for i, nome in enumerate(linhas[0])}
    obtido = {}
    for r in linhas[1:]:
        chave = (r[idx["Código"]], (r[idx["Acabamento"]] or "").lower())
        obtido[chave] = r

    esperado = list(csv.DictReader(open(gabarito, encoding="utf-8")))
    achados = preco_ok = disp_ok = 0
    rev_esperada = rev_pega = 0
    erros = []
    for g in esperado:
        chave = (g["codigo"], g["acabamento"].lower())
        r = obtido.get(chave)
        if g["deve_ir_para_revisao"] == "sim":
            rev_esperada += 1
        if not r:
            erros.append(f"FALTOU    {g['codigo']} {g['acabamento']}")
            continue
        achados += 1
        p_obt = r[idx["Preço (R$)"]]
        p_esp = float(g["preco_final"]) if g["preco_final"] else None
        if (p_obt is None and p_esp is None) or (p_obt is not None and p_esp is not None and abs(p_obt - p_esp) < 0.005):
            preco_ok += 1
        else:
            erros.append(f"PREÇO     {g['codigo']} {g['acabamento']}: obtido {p_obt}, esperado {p_esp}")
        if r[idx["Disponibilidade"]] == g["disponibilidade"]:
            disp_ok += 1
        if g["deve_ir_para_revisao"] == "sim":
            if r[idx["Status"]] == "REVISAR":
                rev_pega += 1
            else:
                erros.append(f"NÃO PEGOU {g['codigo']} {g['acabamento']}: deveria ir para revisão")

    chaves_esp = {(g["codigo"], g["acabamento"].lower()) for g in esperado}
    extras = [k for k in obtido if k not in chaves_esp]
    n_revisar = sum(1 for r in linhas[1:] if r[idx["Status"]] == "REVISAR")
    n = len(esperado)

    print(f"Planilha: {planilha}")
    print(f"Cobertura ............ {achados}/{n} ({achados / n:.0%})")
    print(f"Preço final correto .. {preco_ok}/{n} ({preco_ok / n:.0%})")
    print(f"Disponibilidade ...... {disp_ok}/{n} ({disp_ok / n:.0%})")
    print(f"Armadilhas na revisão  {rev_pega}/{rev_esperada}")
    print(f"Linhas extras ........ {len(extras)}")
    print(f"Carga de revisão ..... {n_revisar} de {len(linhas) - 1} linhas ({n_revisar / max(1, len(linhas) - 1):.0%})")
    for e in erros:
        print("  " + e)
    for k in extras:
        print(f"  EXTRA     {k}")


if __name__ == "__main__":
    main()
