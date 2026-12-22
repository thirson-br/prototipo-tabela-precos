"""Lê uma tabela de preços em PDF e gera a planilha para conferência.

Modos:
    auto  (padrão) leitor local nas páginas que ele reconhece; páginas em formato
          desconhecido vão para a IA. Sem credencial, ficam marcadas para a pessoa.
    local só o leitor sem IA (layouts conhecidos). Nunca precisa de chave.
    ia    a IA lê todas as páginas.

Uso:
    python extrair_precos.py entrada/tabela_exemplo.pdf
    python extrair_precos.py tabela.pdf --modo ia
    python extrair_precos.py tabela.pdf --anterior aprovada_tabela_26.csv
"""
from __future__ import annotations

import argparse
from collections import Counter
from pathlib import Path

import extrator_local
from exportar import exportar
from modelo import Extracao
from regras import processar


def _juntar(base: Extracao, ia: Extracao, paginas: set[int]) -> Extracao:
    """Troca as páginas não reconhecidas pelo que a IA leu nelas."""
    base.itens = [i for i in base.itens if i.pagina not in paginas] + ia.itens
    base.itens.sort(key=lambda i: i.pagina)
    base.erratas += ia.erratas
    base.avisos += ia.avisos
    base.notas.update(ia.notas)
    for p in paginas:
        base.cobertura.pop(p, None)
        base.origem_paginas[p] = "ia"
    return base


def conferir_leitura_ia(pdf: str, ext: Extracao, paginas: set[int]) -> list[str]:
    """Rede de segurança também para a IA: compara os preços da página com os que a IA extraiu."""
    avisos = []
    contagem = extrator_local.contar_precos_por_pagina(pdf, paginas)
    for p in sorted(paginas):
        extraidos = extrator_local._contar_extraidos([i for i in ext.itens if i.pagina == p])
        vistos = contagem.get(p)
        if vistos is None:
            avisos.append(f"Página {p} (lida pela IA): não foi possível contar os preços (página escaneada sem OCR). Conferir.")
            continue
        ext.cobertura[p] = (vistos, extraidos)
        if vistos != extraidos:
            avisos.append(
                f"Página {p} (lida pela IA): {vistos} preços na página, {extraidos} extraídos pela IA. "
                "Conferir antes de publicar."
            )
    return avisos


def extrair(pdf: str, modo: str) -> tuple[Extracao, list[str]]:
    avisos: list[str] = []
    if modo == "ia":
        import extrator_ia
        ext = extrator_ia.extrair(pdf)
        return ext, conferir_leitura_ia(pdf, ext, set(ext.origem_paginas))

    ext = extrator_local.extrair(pdf)
    faltando = ext.paginas_nao_reconhecidas()
    for p in faltando:
        vistos, extraidos = ext.cobertura[p]
        avisos.append(
            f"Página {p}: formato não reconhecido pelo leitor local "
            f"({vistos} preços na página, {extraidos} extraídos)."
        )
    if modo == "auto" and faltando:
        print(f"Páginas em formato desconhecido: {faltando}. Enviando para a IA...")
        try:
            import extrator_ia
            ia = extrator_ia.extrair(pdf, paginas=set(faltando))
            ext = _juntar(ext, ia, set(faltando))
            avisos = [a + " Enviada para a IA." for a in avisos]
            avisos += conferir_leitura_ia(pdf, ext, set(faltando))
        except Exception as erro:  # sem credencial, sem rede etc.
            motivo = "sem credencial" if "auth" in str(erro).lower() or "api_key" in str(erro).lower() else type(erro).__name__
            avisos = [
                a + f" A IA não pôde ser usada ({motivo}); "
                "a página precisa ser lida pela IA ou digitada pela pessoa." for a in avisos
            ]
    for p in ext.paginas_nao_reconhecidas():
        if ext.origem_paginas.get(p) != "ia":
            ext.origem_paginas[p] = "NÃO LIDA"
    for t in ext.nao_interpretado:
        avisos.append(f"Texto de correção/promoção que as regras não interpretaram (conferir): \"{t}\"")
    if modo == "local" and faltando:
        avisos = [a + " Rode com --modo auto ou --modo ia." for a in avisos]
    return ext, avisos


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("pdf")
    ap.add_argument("--modo", choices=["auto", "local", "ia"], default="auto")
    ap.add_argument("--saida", help="caminho do .xlsx (padrão: saida/<nome>.xlsx)")
    ap.add_argument("--anterior", help="CSV da tabela anterior aprovada (codigo, variacao, preco)")
    args = ap.parse_args()

    print(f"Lendo {args.pdf} (modo {args.modo})...")
    ext, avisos_paginas = extrair(args.pdf, args.modo)
    linhas, pendencias = processar(ext, args.anterior)
    pendencias = avisos_paginas + pendencias

    saida = args.saida or Path("saida") / f"{Path(args.pdf).stem}.xlsx"
    exportar(ext, linhas, pendencias, saida, args.modo)

    cont = Counter(l.status for l in linhas)
    origem = Counter(ext.origem_paginas.values())
    print(f"{ext.fornecedor or '(fornecedor não identificado)'} · tabela {ext.tabela or '?'} · vigência {ext.vigencia or '?'}")
    print(f"Páginas com preço: {dict(origem)}")
    print(f"{len(linhas)} linhas: {cont.get('OK', 0)} OK, {cont.get('ATENÇÃO', 0)} atenção, {cont.get('REVISAR', 0)} para revisar")
    for l in linhas:
        if l.status == "REVISAR":
            print(f"  REVISAR  {l.codigo} {l.variacao}: {' | '.join(l.motivos)}")
    for p in pendencias:
        print(f"  PENDÊNCIA {p}")
    if ext.paginas_nao_reconhecidas():
        print("  ATENÇÃO: a tabela NÃO está completa até as páginas acima serem resolvidas. Não publicar.")
    print(f"Planilha: {saida}")


if __name__ == "__main__":
    main()
