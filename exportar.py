"""Gera a planilha final (.xlsx) com as abas Resumo, Preços, Revisar e Condições."""
from __future__ import annotations

from collections import Counter
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation

from modelo import Extracao, LinhaFinal

CORES = {"OK": "E6F4EA", "ATENÇÃO": "FFF4CE", "REVISAR": "FDE2E1"}
CABECALHO = PatternFill("solid", fgColor="1F4E4A")
FORMATO_REAL = '"R$" #,##0.00'

COLUNAS = [
    ("Status", 11), ("Código", 10), ("Produto", 24), ("Configuração", 22), ("Acabamento", 24),
    ("Variação", 34), ("Preço (R$)", 13), ("Disponibilidade", 15), ("Preço cheio (R$)", 15),
    ("Promoção até", 13), ("Valor impresso", 14), ("Medidas (cm)", 16), ("Descrição", 34),
    ("Página", 8), ("Origem", 8), ("Confiança", 10), ("Motivos", 80),
]


def _linha(l: LinhaFinal) -> list:
    return [
        l.status, l.codigo, l.produto, l.configuracao, l.acabamento, l.variacao, l.preco,
        l.disponibilidade, l.preco_cheio, l.validade_promocao, l.preco_impresso, l.medidas,
        l.descricao, l.pagina, l.origem, l.confianca, " | ".join(l.motivos),
    ]


def _cabecalho(ws, colunas):
    ws.append([c for c, _ in colunas])
    for i, (_, larg) in enumerate(colunas, start=1):
        cel = ws.cell(row=1, column=i)
        cel.font = Font(bold=True, color="FFFFFF")
        cel.fill = CABECALHO
        cel.alignment = Alignment(vertical="center", wrap_text=True)
        ws.column_dimensions[get_column_letter(i)].width = larg
    ws.freeze_panes = "C2"


def _formatar_linhas(ws, inicio: int, col_status: int = 1, cols_reais=(7, 9)):
    for r in range(inicio, ws.max_row + 1):
        status = ws.cell(row=r, column=col_status).value
        if status in CORES:
            ws.cell(row=r, column=col_status).fill = PatternFill("solid", fgColor=CORES[status])
        for c in cols_reais:
            ws.cell(row=r, column=c).number_format = FORMATO_REAL
        ws.cell(row=r, column=16).number_format = "0%"


def exportar(ext: Extracao, linhas: list[LinhaFinal], pendencias: list[str], destino: str | Path, modo: str) -> Path:
    wb = Workbook()

    # --- Resumo -------------------------------------------------------------
    ws = wb.active
    ws.title = "Resumo"
    cont = Counter(l.status for l in linhas)
    disp = Counter(l.disponibilidade for l in linhas)
    produtos = len({l.codigo for l in linhas})
    dados = [
        ("Fornecedor", ext.fornecedor), ("Tabela nº", ext.tabela), ("Vigência", ext.vigencia),
        ("Modo de extração", modo),
        ("Origem das páginas", ", ".join(f"p.{p}: {o}" for p, o in sorted(ext.origem_paginas.items()))),
        ("Situação", "INCOMPLETA: páginas com leitura pendente " + str(ext.paginas_nao_reconhecidas()) + ". Não publicar."
         if ext.paginas_nao_reconhecidas() else "Todas as páginas com preço foram lidas"), ("", ""),
        ("Códigos (SKUs)", produtos), ("Linhas (produto × variação)", len(linhas)),
        ("Com preço", disp.get("disponível", 0)), ("Sob consulta", disp.get("sob consulta", 0)),
        ("Não oferecidas (—)", disp.get("indisponível", 0)), ("", ""),
        ("OK: pode subir direto", cont.get("OK", 0)),
        ("ATENÇÃO: sobe, mas tem regra (errata, promoção, OCR...)", cont.get("ATENÇÃO", 0)),
        ("REVISAR: precisa de decisão humana", cont.get("REVISAR", 0)),
    ]
    for k, v in dados:
        ws.append([k, v])
    if pendencias:
        ws.append([])
        ws.append(["Pendências gerais"])
        for p in pendencias:
            ws.append(["", p])
    ws.column_dimensions["A"].width = 52
    ws.column_dimensions["B"].width = 60
    for r in range(1, ws.max_row + 1):
        ws.cell(row=r, column=1).font = Font(bold=True)
    for r in range(1, ws.max_row + 1):
        rotulo = str(ws.cell(row=r, column=1).value or "")
        for status in CORES:
            if rotulo.startswith(status + ":"):
                ws.cell(row=r, column=1).fill = PatternFill("solid", fgColor=CORES[status])
        if rotulo == "Situação" and ext.paginas_nao_reconhecidas():
            ws.cell(row=r, column=2).fill = PatternFill("solid", fgColor=CORES["REVISAR"])
            ws.cell(row=r, column=2).font = Font(bold=True)

    # --- Preços -------------------------------------------------------------
    ws = wb.create_sheet("Preços")
    _cabecalho(ws, COLUNAS)
    for l in linhas:
        ws.append(_linha(l))
    _formatar_linhas(ws, 2)
    ws.auto_filter.ref = ws.dimensions

    # --- Revisar (fila da pessoa) --------------------------------------------
    ws = wb.create_sheet("Revisar")
    cols = COLUNAS + [("Decisão", 14), ("Preço corrigido (R$)", 16), ("Comentário", 30)]
    _cabecalho(ws, cols)
    ordem = {"REVISAR": 0, "ATENÇÃO": 1}
    fila = sorted((l for l in linhas if l.status != "OK"), key=lambda l: (ordem[l.status], l.pagina))
    for l in fila:
        ws.append(_linha(l) + ["", None, ""])
    _formatar_linhas(ws, 2, cols_reais=(7, 9, 19))
    if ws.max_row > 1:  # validação sem intervalo deixa o arquivo inválido para o Excel
        dv = DataValidation(type="list", formula1='"Aprovar,Corrigir,Excluir"', allow_blank=True)
        dv.add(f"R2:R{ws.max_row}")
        ws.add_data_validation(dv)
    ws.auto_filter.ref = ws.dimensions

    # --- Condições ----------------------------------------------------------
    ws = wb.create_sheet("Condições")
    ws.append(["Tipo", "Texto"])
    for c in ext.condicoes:
        ws.append(["Condição geral", c])
    for e in ext.erratas:
        ws.append(["Errata", e.texto])
    for a in ext.avisos:
        ws.append([f"Aviso ({a.tipo})", a.texto])
    for marca, nota in ext.notas.items():
        ws.append([f"Nota {marca}", nota])
    ws.column_dimensions["A"].width = 22
    ws.column_dimensions["B"].width = 110
    for c in ws[1]:
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = CABECALHO

    destino = Path(destino)
    destino.parent.mkdir(parents=True, exist_ok=True)
    wb.save(destino)
    return destino
