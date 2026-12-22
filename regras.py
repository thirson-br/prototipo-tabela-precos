"""Regras determinísticas: normalização, erratas, promoções e validações.

Esta camada é a mesma para os dois extratores (local e IA). É aqui que fica a
"conferência automática" que decide o que vai para a pessoa revisar.
"""
from __future__ import annotations

import csv
import re
import statistics
from collections import defaultdict
from pathlib import Path

from modelo import Extracao, LinhaFinal

LIMIAR_DESVIO_GRADE = 0.25  # 25% fora do padrão das outras linhas
LIMIAR_VARIACAO_ANTERIOR = 0.15  # 15% de mudança contra a tabela anterior
LIMIAR_CONFIANCA = 0.75


def preco_br(texto: str) -> tuple[float | None, bool]:
    """'12.950,00' -> (12950.0, True). Devolve (valor, formato_padrao)."""
    t = texto.replace("R$", "").strip().rstrip(".")
    if m := re.fullmatch(r"\d{1,3}(?:\.\d{3})*,\d{2}", t):
        return float(t.replace(".", "").replace(",", ".")), True
    if re.fullmatch(r"\d{1,3}(?:\.\d{3})+", t):  # "2.350": milhar sem centavos
        return float(t.replace(".", "")), False
    if re.fullmatch(r"\d+", t):
        return float(t), False
    return None, False


def _fmt(v: float | None) -> str:
    if v is None:
        return "-"
    return f"{v:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def _norm(t: str) -> str:
    return re.sub(r"\s+", " ", t.lower()).strip()


def normalizar(ext: Extracao) -> list[LinhaFinal]:
    linhas: list[LinhaFinal] = []
    for it in ext.itens:
        bruto = it.preco_texto.strip()
        preco, padrao = preco_br(bruto)
        if "consulta" in bruto.lower():
            disp = "sob consulta"
        elif bruto in {"—", "-", "–", ""}:
            disp = "indisponível"
        else:
            disp = "disponível"
        l = LinhaFinal(
            codigo=it.codigo.strip(),
            produto=it.produto.strip(),
            configuracao=it.configuracao.strip(),
            acabamento=it.acabamento.strip(),
            variacao=it.variacao,
            preco=preco,
            disponibilidade=disp,
            pagina=it.pagina,
            descricao=it.descricao.strip(),
            medidas=re.sub(r"\s*cm$", "", it.medidas.replace(" x ", " × ")).strip(),
            preco_impresso=bruto,
            origem=it.origem,
            confianca=it.confianca,
        )
        if disp == "sob consulta":
            l.marcar("ATENÇÃO", "Sem preço na tabela: 'sob consulta'. Não sobe para o sistema.")
        elif disp == "indisponível":
            l.marcar("ATENÇÃO", "Combinação não oferecida ('—'). Não sobe para o sistema.")
        elif preco is None:
            l.marcar("REVISAR", f"Não foi possível ler o preço: '{bruto}'.")
        elif not padrao:
            l.marcar("REVISAR", f"Preço impresso fora do padrão ('{bruto}'); lido como R$ {_fmt(preco)}. Confirmar.")

        if it.preco_riscado_texto:
            cheio, _ = preco_br(it.preco_riscado_texto)
            l.preco_cheio = cheio
            nota = ext.notas.get(it.marcador, "") if it.marcador else ""
            if m := re.search(r"\d{2}/\d{2}/\d{4}", nota):
                l.validade_promocao = m.group(0)
            l.marcar(
                "ATENÇÃO",
                f"Promoção: R$ {_fmt(cheio)} riscado, vale R$ {_fmt(preco)}"
                + (f" até {l.validade_promocao}." if l.validade_promocao else " (sem data de fim)."),
            )
        if it.origem == "ocr":
            if it.confianca < LIMIAR_CONFIANCA:
                l.marcar("REVISAR", f"Página escaneada lida por OCR com confiança baixa ({it.confianca:.0%}).")
            else:
                l.marcar("ATENÇÃO", f"Página escaneada, lida por OCR (confiança {it.confianca:.0%}).")
        elif it.origem == "ia" and it.confianca < LIMIAR_CONFIANCA:
            l.marcar("REVISAR", f"A IA marcou leitura incerta ({it.confianca:.0%}).")
        if not l.produto:
            l.marcar("REVISAR", "Produto sem nome.")
        linhas.append(l)
    return linhas


def aplicar_erratas(ext: Extracao, linhas: list[LinhaFinal]) -> list[str]:
    """Aplica as correções do próprio fornecedor. Devolve avisos de erratas que não acharam item."""
    pendencias = []
    for e in ext.erratas:
        novo, _ = preco_br(e.preco_texto)
        alvo = [l for l in linhas if l.codigo == e.codigo and _norm(e.variacao) in _norm(l.variacao)]
        if len(alvo) != 1:
            pendencias.append(f"Errata não aplicada automaticamente ({len(alvo)} itens compatíveis): {e.texto}")
            for l in alvo:
                l.marcar("REVISAR", f"Errata ambígua: {e.texto}")
            continue
        l = alvo[0]
        antigo = l.preco
        l.preco = novo
        l.disponibilidade = "disponível"
        l.marcar("ATENÇÃO", f"Errata do fornecedor aplicada: impresso R$ {_fmt(antigo)}, vale R$ {_fmt(novo)}.")
    for a in ext.avisos:
        alvo = [l for l in linhas if l.codigo == a.codigo and (not a.variacao or _norm(a.variacao) in _norm(l.variacao))]
        if not alvo:
            pendencias.append(f"Aviso sem item correspondente: {a.texto}")
        for l in alvo:
            if a.tipo == "fora_de_linha":
                l.marcar("ATENÇÃO", f"Sai de linha em {a.data}.")
            elif a.tipo == "fim_promocao":
                l.validade_promocao = l.validade_promocao or a.data
                if not any("Promoção" in m for m in l.motivos):
                    l.marcar("ATENÇÃO", f"Promoção até {a.data}.")
            else:
                l.marcar("ATENÇÃO", a.texto)
    return pendencias


def validar_padrao_de_precos(linhas: list[LinhaFinal]) -> None:
    """Acha preços fora do padrão comparando cada acabamento com as outras linhas.

    Ex.: em quase todos os sofás, Grade 2 custa ~7% a mais que Grade 1. Se uma
    linha foge muito disso, provavelmente é erro de digitação do fornecedor.
    """
    por_sku: dict[str, list[LinhaFinal]] = defaultdict(list)
    for l in linhas:
        if l.preco:
            por_sku[l.codigo].append(l)

    # razão de cada acabamento contra a mediana do próprio SKU
    razoes: dict[str, list[float]] = defaultdict(list)
    for itens in por_sku.values():
        if len(itens) < 3:
            continue
        base = statistics.median(i.preco for i in itens)
        for i in itens:
            razoes[_norm(i.acabamento)].append(i.preco / base)
    padrao = {k: statistics.median(v) for k, v in razoes.items() if len(v) >= 3}

    for itens in por_sku.values():
        comparaveis = [i for i in itens if _norm(i.acabamento) in padrao]
        if len(comparaveis) < 3:
            continue
        # base robusta: o que cada preço "sugere" como base, pela mediana
        base = statistics.median(i.preco / padrao[_norm(i.acabamento)] for i in comparaveis)
        for i in comparaveis:
            esperado = base * padrao[_norm(i.acabamento)]
            desvio = i.preco / esperado - 1
            if abs(desvio) > LIMIAR_DESVIO_GRADE:
                i.marcar(
                    "REVISAR",
                    f"Preço fora do padrão: R$ {_fmt(i.preco)} contra ~R$ {_fmt(round(esperado, -1))} esperado "
                    f"pelas outras opções do produto ({desvio:+.0%}). Possível erro de digitação.",
                )


def validar_duplicados(linhas: list[LinhaFinal]) -> None:
    vistos: dict[tuple, LinhaFinal] = {}
    for l in linhas:
        chave = (l.codigo, _norm(l.variacao))
        if chave in vistos:
            l.marcar("REVISAR", "Item duplicado (mesmo código e variação).")
            vistos[chave].marcar("REVISAR", "Item duplicado (mesmo código e variação).")
        vistos[chave] = l


def comparar_com_anterior(linhas: list[LinhaFinal], caminho_csv: str | Path) -> list[str]:
    """Compara com a planilha aprovada da tabela anterior (colunas: codigo, variacao, preco)."""
    anterior: dict[tuple, float] = {}
    with open(caminho_csv, encoding="utf-8") as f:
        for r in csv.DictReader(f):
            if r.get("preco"):
                anterior[(r["codigo"], _norm(r["variacao"]))] = float(r["preco"])
    atuais = set()
    for l in linhas:
        chave = (l.codigo, _norm(l.variacao))
        atuais.add(chave)
        if chave not in anterior:
            l.marcar("ATENÇÃO", "Item novo (não existia na tabela anterior).")
        elif l.preco and abs(l.preco / anterior[chave] - 1) > LIMIAR_VARIACAO_ANTERIOR:
            l.marcar("REVISAR", f"Mudou {l.preco / anterior[chave] - 1:+.0%} contra a tabela anterior (R$ {_fmt(anterior[chave])}).")
    return [f"Saiu da tabela: {c} {v}" for (c, v) in anterior if (c, v) not in atuais]


def processar(ext: Extracao, anterior: str | None = None) -> tuple[list[LinhaFinal], list[str]]:
    linhas = normalizar(ext)
    pendencias = aplicar_erratas(ext, linhas)
    validar_padrao_de_precos(linhas)
    validar_duplicados(linhas)
    if anterior:
        pendencias += comparar_com_anterior(linhas, anterior)
    return linhas, pendencias
