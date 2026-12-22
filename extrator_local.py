"""Extrator sem IA (não precisa de chave de API) para LAYOUTS CONHECIDOS.

Lê a camada de texto do PDF com pdfplumber e, nas páginas escaneadas, faz OCR
com Tesseract. Entende só dois layouts, os do PDF de exemplo:

* matriz: cabeçalho "Código ... Grade 1 ... Couro", uma coluna por acabamento
* lista: produto em negrito, "CÓDIGO · medidas" e linhas "acabamento ..... R$ preço"

Ele NÃO é a solução para formatos novos: isso é papel do modo IA. Por isso ele
tem uma rede de segurança que não depende de layout: conta quantos preços existem
em cada página e quantos ele conseguiu extrair. Se os números não batem, a página
é marcada como "não reconhecida" e vai para a IA (modo auto) ou para a pessoa.
Assim um formato desconhecido nunca vira uma planilha incompleta silenciosa.
"""
from __future__ import annotations

import io
import re
import shutil
import statistics
import subprocess
import tempfile
from pathlib import Path

import numpy as np
import pdfplumber
from PIL import Image, ImageFilter

from modelo import Aviso, Errata, Extracao, ItemBruto

RE_CODIGO = re.compile(r"^[A-Z]{1,5}-?[0-9O]{2,4}$")
RE_PRECO = re.compile(r"^-?(?:\d{1,3}(?:\.\d{3})+(?:,\d{2})?|\d+,\d{2})\.?$")
RE_ROTULO_PRECO = re.compile(r"grade|couro|preço|preco|r\$", re.I)
RE_MEDIDA = re.compile(r"\d+\s*[×x]\s*\d+|Ø")
TOKENS_SEM_PRECO = {"—", "-", "–", "sob", "consulta"}


# ----------------------------------------------------------------------------
# Utilidades de layout
# ----------------------------------------------------------------------------

def _agrupar_linhas(palavras: list[dict], tolerancia: float = 3.0) -> list[list[dict]]:
    """Agrupa palavras na mesma altura (top) em linhas, ordenadas da esquerda para a direita."""
    linhas: list[list[dict]] = []
    for p in sorted(palavras, key=lambda p: (round(p["top"]), p["x0"])):
        if linhas and abs(linhas[-1][0]["top"] - p["top"]) <= tolerancia:
            linhas[-1].append(p)
        else:
            linhas.append([p])
    return [sorted(l, key=lambda p: p["x0"]) for l in linhas]


def _texto(palavras: list[dict]) -> str:
    return " ".join(p["text"] for p in palavras).strip()


def _eh_token_preco(t: str) -> bool:
    return bool(RE_PRECO.match(t)) or t in TOKENS_SEM_PRECO


def _limpar_preco_ocr(t: str) -> str:
    # OCR às vezes cola um traço ou ponto: "-5.640,00", "4.250,00."
    return t.strip(".").lstrip("-") if re.search(r"\d", t) else t


# ----------------------------------------------------------------------------
# Layout "matriz" (págs. 2, 3 e 5 do exemplo)
# ----------------------------------------------------------------------------

def _colunas_do_cabecalho(linha: list[dict]) -> list[dict]:
    altura = statistics.median(p["bottom"] - p["top"] for p in linha)
    colunas: list[dict] = []
    for p in linha:
        if colunas and p["x0"] - colunas[-1]["x1"] < altura * 1.2:
            colunas[-1]["rotulo"] += " " + p["text"]
            colunas[-1]["x1"] = p["x1"]
        else:
            colunas.append({"rotulo": p["text"], "x0": p["x0"], "x1": p["x1"]})
    for c in colunas:
        c["preco"] = bool(RE_ROTULO_PRECO.search(c["rotulo"]))
        c["centro"] = (c["x0"] + c["x1"]) / 2
    return colunas


def _eh_cabecalho(linha: list[dict]) -> bool:
    t = _texto(linha).lower()
    return t.startswith("código") and bool(RE_ROTULO_PRECO.search(t))


RE_FIM_TABELA = re.compile(r"página \d+ de \d+|continua na próxima|documento fictício", re.I)


def _nome_coluna(rotulo: str) -> str:
    r = rotulo.lower()
    for chave in ("código", "produto", "configuração", "medidas", "acabamento"):
        if chave in r:
            return chave
    return r


def _parse_matriz(linhas: list[list[dict]], pagina: int, origem: str, contexto: dict) -> list[ItemBruto]:
    """`contexto` guarda o último produto entre páginas (tabela que continua na página seguinte)."""
    itens: list[ItemBruto] = []
    colunas: list[dict] | None = None
    atual: dict | None = None
    ultima_foi_sku = False

    for linha in linhas:
        if _eh_cabecalho(linha):
            colunas = _colunas_do_cabecalho(linha)
            atual, ultima_foi_sku = None, False
            continue
        if not colunas:
            continue
        if RE_FIM_TABELA.search(_texto(linha)):
            colunas = None
            continue
        col_preco = [c for c in colunas if c["preco"]]
        col_texto = [c for c in colunas if not c["preco"]]
        inicio_precos = min(c["x0"] for c in col_preco) - 25

        celulas: dict[str, list[str]] = {}
        precos: dict[str, list[str]] = {}
        confs: list[float] = []
        for p in linha:
            centro = (p["x0"] + p["x1"]) / 2
            if _eh_token_preco(p["text"]) and centro >= inicio_precos:
                c = min(col_preco, key=lambda c: abs(c["centro"] - centro))
                precos.setdefault(c["rotulo"], []).append(_limpar_preco_ocr(p["text"]))
            else:
                candidatas = [c for c in col_texto if c["x0"] <= p["x0"] + 4] or col_texto[:1]
                c = max(candidatas, key=lambda c: c["x0"])
                celulas.setdefault(_nome_coluna(c["rotulo"]), []).append(p["text"])
            confs.append(p.get("conf", 1.0))

        txt = {k: " ".join(v) for k, v in celulas.items()}
        codigo = txt.get("código", "").split(" ")[0] if txt.get("código") else ""
        if codigo and RE_CODIGO.match(codigo):
            codigo = re.sub(r"(?<=-)(\w*)O", lambda m: m.group(1) + "0", codigo)  # OCR: O -> 0
            produto = txt.get("produto", "") or contexto.get("produto", "")
            contexto["produto"] = produto
            atual = {
                "codigo": codigo,
                "produto": produto,
                "configuracao": txt.get("configuração", ""),
                "medidas": txt.get("medidas", ""),
                "descricao": "",
            }
            ultima_foi_sku = True
        elif atual and not precos and txt.get("produto") and not txt.get("código") and ultima_foi_sku:
            atual["descricao"] = txt["produto"]
            for it in itens:
                if it.codigo == atual["codigo"]:
                    it.descricao = atual["descricao"]
            ultima_foi_sku = False
            continue
        elif not (atual and precos):
            ultima_foi_sku = False
            continue

        acabamento_texto = txt.get("acabamento", "")
        conf_linha = round(min(confs) if confs else 1.0, 2)
        for c in col_preco:
            if c["rotulo"] not in precos:
                continue
            valor = " ".join(precos[c["rotulo"]])
            rotulo = "" if c["rotulo"].lower().startswith("preç") else c["rotulo"]
            itens.append(
                ItemBruto(
                    codigo=atual["codigo"],
                    produto=atual["produto"],
                    configuracao=atual["configuracao"],
                    acabamento=" ".join(x for x in (acabamento_texto, rotulo) if x),
                    preco_texto=valor,
                    pagina=pagina,
                    descricao=atual["descricao"],
                    medidas=atual["medidas"],
                    origem=origem,
                    confianca=conf_linha,
                )
            )
    return itens


# ----------------------------------------------------------------------------
# Layout "lista" (pág. 4 do exemplo)
# ----------------------------------------------------------------------------

RE_SKU_LISTA = re.compile(r"^([A-Z]{2,4}-\d{2,3})\s*·\s*(.+)$")
RE_RS = re.compile(r"R\$\s*(\d{1,3}(?:\.\d{3})*(?:,\d{2})?)")


def _riscado(palavra: dict, tracos: list[dict]) -> bool:
    meio = (palavra["top"] + palavra["bottom"]) / 2
    altura = palavra["bottom"] - palavra["top"]
    for l in tracos:
        horizontal = abs(l["top"] - l["bottom"]) < 1
        cobre = l["x0"] <= palavra["x0"] + 2 and l["x1"] >= palavra["x1"] - 2
        if horizontal and cobre and abs(l["top"] - meio) < altura * 0.35:
            return True
    return False


def _parse_lista(linhas: list[list[dict]], tracos: list[dict], pagina: int) -> tuple[list[ItemBruto], dict]:
    itens: list[ItemBruto] = []
    notas: dict[str, str] = {}
    produto = descricao = codigo = medidas = configuracao = ""
    lendo_descricao = False

    for linha in linhas:
        t = _texto(linha)
        negrito_grande = all("Bold" in p.get("fontname", "") and p.get("size", 0) >= 10 for p in linha)
        if t.startswith("*"):
            notas["*"] = t.lstrip("* ").strip()
            continue
        if negrito_grande:
            produto, descricao, codigo, lendo_descricao = t, "", "", True
            continue
        m = RE_SKU_LISTA.match(t)
        if m:
            codigo, resto = m.group(1), m.group(2).strip()
            medidas, configuracao = (resto, "") if RE_MEDIDA.search(resto) and "Assento" not in resto else ("", resto)
            lendo_descricao = False
            continue
        tem_preco = bool(RE_RS.search(t)) or "sob consulta" in t
        if codigo and tem_preco:
            rotulo = re.split(r"\s*(?:\.\s*){3,}", t)[0]
            rotulo = rotulo.split(" R$")[0].strip()
            marcador = "*" if rotulo.endswith("*") else ""
            rotulo = rotulo.rstrip("*").strip()
            palavras_preco = [p for p in linha if re.match(r"^\d{1,3}(?:\.\d{3})*(?:,\d{2})?$", p["text"])]
            ativos = [p["text"] for p in palavras_preco if not _riscado(p, tracos)]
            riscados = [p["text"] for p in palavras_preco if _riscado(p, tracos)]
            preco = ativos[-1] if ativos else ("sob consulta" if "sob consulta" in t else "")
            itens.append(
                ItemBruto(
                    codigo=codigo,
                    produto=produto,
                    configuracao=configuracao,
                    acabamento=rotulo,
                    preco_texto=preco,
                    preco_riscado_texto=riscados[0] if riscados else "",
                    marcador=marcador,
                    pagina=pagina,
                    descricao=descricao,
                    medidas=medidas,
                )
            )
            continue
        if lendo_descricao and produto:
            descricao = (descricao + " " + t).strip()
    return itens, notas


# ----------------------------------------------------------------------------
# OCR (pág. 5 do exemplo)
# ----------------------------------------------------------------------------

def _preparar_imagem(img: Image.Image) -> Image.Image:
    """Tira ruído, endireita a página e inverte faixas escuras (cabeçalho branco no preto)."""
    img = img.convert("L").filter(ImageFilter.MedianFilter(3))
    pequena = img.resize((img.width // 2, img.height // 2))
    melhor = (0.0, 0.0)
    for ang in np.arange(-3, 3.01, 0.1):
        v = (np.asarray(pequena.rotate(ang, fillcolor=255)) < 128).sum(axis=1).astype(float).var()
        if v > melhor[0]:
            melhor = (v, float(ang))
    img = img.rotate(melhor[1], fillcolor=255, resample=Image.BICUBIC)
    a = np.asarray(img).copy()
    escuras = a.mean(axis=1) < 110
    a[escuras] = 255 - a[escuras]
    return Image.fromarray(a).resize((img.width * 2, img.height * 2), Image.LANCZOS)


def _tesseract() -> str | None:
    """Acha o Tesseract no PATH ou no local padrão do instalador do Windows."""
    import os
    locais = [os.environ.get("TESSERACT_CMD"), shutil.which("tesseract")]
    for base in ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA"):
        raiz = os.environ.get(base)
        if raiz:
            locais += [Path(raiz) / "Tesseract-OCR" / "tesseract.exe",
                       Path(raiz) / "Programs" / "Tesseract-OCR" / "tesseract.exe"]
    for c in locais:
        if c and Path(c).exists():
            return c
    return None


def _ocr_linhas(pagina_pdf) -> list[list[dict]]:
    exe = _tesseract()
    if not exe:
        raise RuntimeError(
            "Página escaneada encontrada, mas o Tesseract não foi encontrado. Instale-o (com o idioma "
            "português) ou informe o caminho: set TESSERACT_CMD=C:\\caminho\\tesseract.exe"
        )
    if pagina_pdf.images:
        im = pagina_pdf.images[0]
        stream = im["stream"]
        dados = stream.get_data()
        img = Image.open(io.BytesIO(dados))  # sem arquivo temporário (funciona no Windows)
        img.load()
    else:
        img = pagina_pdf.to_image(resolution=150).original
    img = _preparar_imagem(img)
    with tempfile.TemporaryDirectory() as d:
        caminho = Path(d) / "pagina.png"
        img.save(caminho)
        r = subprocess.run(
            [exe, str(caminho), "-", "-l", "por", "--psm", "6", "tsv"],
            capture_output=True, text=True, encoding="utf-8",
        )
        if r.returncode != 0:
            raise RuntimeError(
                f"O Tesseract em {exe} falhou. Se o erro fala em 'por.traineddata', reinstale "
                f"marcando o idioma Portuguese. Detalhe: {r.stderr.strip()[:200]}"
            )
        tsv = r.stdout
    linhas: dict[tuple, list[dict]] = {}
    for registro in tsv.splitlines()[1:]:
        cols = registro.split("\t")
        if len(cols) < 12 or not cols[11].strip():
            continue
        conf = float(cols[10])
        if conf < 30:  # ruído do escaneamento
            continue
        x, y, w, h = map(int, cols[6:10])
        linhas.setdefault((cols[2], cols[3], cols[4]), []).append(
            {"text": cols[11], "x0": x, "x1": x + w, "top": y, "bottom": y + h, "conf": conf / 100}
        )
    return [sorted(v, key=lambda p: p["x0"]) for v in linhas.values()]


# ----------------------------------------------------------------------------
# Rede de segurança: quantos preços há na página?
# ----------------------------------------------------------------------------

RE_NUMERO_PRECO = re.compile(r"^R?\$?(\d{1,3}(?:\.\d{3})+(?:,\d{2})?|\d+,\d{2})[.;]?$")


def _contar_precos(palavras: list[dict]) -> int:
    """Conta números com cara de preço (ex.: 1.390,00 · 2.350 · 890,00), seja qual for o layout."""
    return sum(1 for p in palavras if RE_NUMERO_PRECO.match(p["text"].lstrip("-")))


def _contar_extraidos(itens: list[ItemBruto]) -> int:
    return sum(
        (1 if re.search(r"\d", i.preco_texto) else 0) + (1 if i.preco_riscado_texto else 0) for i in itens
    )


def contar_precos_por_pagina(caminho_pdf: str | Path, paginas: set[int] | None = None) -> dict[int, int | None]:
    """Quantos preços cada página tem, independente de quem leu (leitor local ou IA).

    Serve para conferir a leitura da IA também. Página escaneada é contada por OCR;
    sem Tesseract, devolve None (não dá para contar).
    """
    contagem: dict[int, int | None] = {}
    with pdfplumber.open(caminho_pdf) as pdf:
        for n, pag in enumerate(pdf.pages, start=1):
            if paginas is not None and n not in paginas:
                continue
            palavras = pag.extract_words()
            if len(palavras) < 5 and pag.images:
                try:
                    contagem[n] = _contar_precos([p for l in _ocr_linhas(pag) for p in l])
                except RuntimeError:
                    contagem[n] = None
                continue
            topo = min((p["top"] for p in palavras if p["text"] == "Correções" and p["top"] > 100), default=pag.height)
            contagem[n] = _contar_precos([p for p in palavras if p["top"] < topo - 5])
    return contagem


# ----------------------------------------------------------------------------
# Metadados, condições e erratas
# ----------------------------------------------------------------------------

def _metadados(texto: str, ext: Extracao) -> None:
    linhas = [l.strip() for l in texto.splitlines() if l.strip()]
    if linhas:
        ext.fornecedor = re.split(r"\s{2,}|TABELA", linhas[0])[0].strip()
    if m := re.search(r"TABELA DE PREÇOS\s*N[º°o]\s*(\d+)", texto, re.I):
        ext.tabela = m.group(1)
    if m := re.search(r"[Vv]igência a partir de (\d{2}/\d{2}/\d{4})", texto):
        ext.vigencia = m.group(1)
    if "Condições gerais" in texto:
        bloco = texto.split("Condições gerais", 1)[1]
        for l in bloco.splitlines():
            if m := re.match(r"\s*\d+\.\s+(.*)", l):
                ext.condicoes.append(m.group(1).strip())
            elif ext.condicoes and l.strip() == "":
                continue
            elif ext.condicoes and not re.match(r"\s*\d+\.", l):
                break


def _erratas(texto: str, ext: Extracao) -> None:
    plano = re.sub(r"\s+", " ", texto)
    # Rede de segurança: se há linguagem de correção/promoção que as regras abaixo não entenderam,
    # avisa em vez de ignorar (outro fornecedor vai escrever errata de outro jeito).
    for trecho in re.split(r"(?<=[.!?])\s+|•|\n", texto):
        trecho = trecho.strip()
        if re.search(r"errata|corrige|correç|retifica|onde se lê|promoç|reajuste", trecho, re.I) and "página" not in trecho.lower():
            ext.nao_interpretado.append(trecho)
    for m in re.finditer(r"\(([A-Z]{2,4}-\d{2,3})\),\s*([^:•]+?):\s*R\$\s*([\d\.,]+\d)", plano):
        ext.erratas.append(Errata(m.group(1), m.group(2).strip(), m.group(3), m.group(0)))
    for m in re.finditer(r"em ([\wÀ-ú]+) \(([A-Z]{2,4}-\d{2,3})\) sai de linha em (\d{2}/\d{2}/\d{4})", plano):
        ext.avisos.append(Aviso(m.group(2), m.group(1), "fora_de_linha", m.group(3), m.group(0)))
    for m in re.finditer(
        r"em ([\wÀ-ú]+) \(([A-Z]{2,4}-\d{2,3})\): depois de (\d{2}/\d{2}/\d{4}), volta a valer R\$ ([\d\.,]+\d)", plano
    ):
        ext.avisos.append(Aviso(m.group(2), m.group(1), "fim_promocao", m.group(3), m.group(0)))
    entendidos = {e.codigo for e in ext.erratas} | {a.codigo for a in ext.avisos}
    ext.nao_interpretado = [
        t for t in ext.nao_interpretado
        if not any(c in t for c in entendidos) and not any(n[:30] in t for n in ext.notas.values())
        and "Correções desta edição" not in t
    ]


# ----------------------------------------------------------------------------
# Entrada principal
# ----------------------------------------------------------------------------

def extrair(caminho_pdf: str | Path) -> Extracao:
    ext = Extracao()
    texto_completo = []
    contexto: dict = {}
    with pdfplumber.open(caminho_pdf) as pdf:
        for n, pag in enumerate(pdf.pages, start=1):
            palavras = pag.extract_words(extra_attrs=["fontname", "size"])
            if len(palavras) < 5 and pag.images:
                try:
                    linhas = _ocr_linhas(pag)
                except RuntimeError as erro:
                    print(f"  Aviso (página {n}): {erro}")
                    ext.cobertura[n] = (1, 0)  # página escaneada não lida: segue para a IA ou para a pessoa
                    ext.origem_paginas[n] = "ocr"
                    continue
                itens = _parse_matriz(linhas, n, origem="ocr", contexto=contexto)
                ext.itens += itens
                ext.cobertura[n] = (_contar_precos([p for l in linhas for p in l]), _contar_extraidos(itens))
                ext.origem_paginas[n] = "ocr"
                continue

            texto = pag.extract_text() or ""
            texto_completo.append(texto)
            if n == 1:
                _metadados(texto, ext)

            linhas = _agrupar_linhas(palavras)
            # o quadro de correções tem preços, mas não são itens: fica fora da contagem
            topo_quadro = min(
                (p["top"] for p in palavras if p["text"] == "Correções" and p["top"] > 100), default=pag.height
            )
            itens_pagina: list[ItemBruto] = []
            if any(_eh_cabecalho(l) for l in linhas):
                itens_pagina = _parse_matriz(linhas, n, origem="texto", contexto=contexto)
            elif re.search(r"(?:\.\s*){5,}R\$", texto):
                # duas colunas acima do quadro de correções; o quadro ocupa a largura toda
                meio = pag.width / 2
                for lado in (lambda p: p["x0"] < meio, lambda p: p["x0"] >= meio):
                    sel = [p for p in palavras if lado(p) and 60 < p["top"] < topo_quadro - 5]
                    itens, notas = _parse_lista(_agrupar_linhas(sel), pag.lines, n)
                    itens_pagina += itens
                    ext.notas.update(notas)
            ext.itens += itens_pagina
            vistos = _contar_precos([p for p in palavras if p["top"] < topo_quadro - 5])
            if vistos or itens_pagina:
                ext.cobertura[n] = (vistos, _contar_extraidos(itens_pagina))
                ext.origem_paginas[n] = "local"
    _erratas("\n".join(texto_completo), ext)
    return ext
