"""Extrator com IA (Claude, com visão).

Cada página vai como imagem + texto bruto (quando existe). O modelo devolve um
JSON com esquema fixo (structured outputs), uma linha por variação. A IA só
TRANSCREVE: não corrige preço, não aplica errata. Correções e validações ficam
em regras.py, que é igual para os dois modos. Assim a IA lida com a variedade
de layouts e as regras de negócio continuam auditáveis.

Credencial: `ant auth login` ou a variável ANTHROPIC_API_KEY.
"""
from __future__ import annotations

import base64
import io

import pdfplumber
from pydantic import BaseModel, Field

from modelo import Aviso, Errata, Extracao, ItemBruto

MODELO = "claude-opus-5-5"

INSTRUCOES = """Você transcreve tabelas de preço de fornecedores de móveis para dados estruturados.

Regras:
- Uma linha por combinação vendável (produto × configuração × acabamento). Em tabelas em matriz
  (ex.: colunas Grade 1, Grade 2, Couro), crie uma linha para cada célula.
- Repita o nome do produto em todas as linhas, mesmo quando a tabela só o imprime na primeira.
- Copie o preço EXATAMENTE como impresso (ex.: "12.950,00", "2.350", "sob consulta", "—").
  Não corrija nada, mesmo que pareça errado: a conferência é feita depois.
- Se houver um preço riscado e outro ao lado, o riscado vai em preco_riscado e o válido em preco.
- Se o item tem asterisco ou outra marca de nota, coloque a marca em marcador e o texto da nota em notas.
- Correções/erratas publicadas pelo fornecedor vão em erratas, não altere os itens por causa delas.
- Datas de saída de linha e de fim de promoção vão em avisos.
- confianca: 1.0 quando a leitura é nítida; menos quando a imagem está ruim ou o valor é ambíguo.
- Ignore cabeçalhos, rodapés, sumário e dados de contato."""


class ItemIA(BaseModel):
    codigo: str
    produto: str
    configuracao: str = Field(description="ex.: '3 lugares', 'Módulo de canto'; vazio se não houver")
    acabamento: str = Field(description="ex.: 'Grade 2', 'Couro', 'Freijó, tecido Grade 1'")
    preco: str = Field(description="exatamente como impresso")
    preco_riscado: str = Field(description="preço riscado, se houver; senão vazio")
    marcador: str
    medidas: str
    descricao: str
    confianca: float


class ErrataIA(BaseModel):
    codigo: str
    variacao: str = Field(description="acabamento ou configuração a que a correção se refere")
    preco_corrigido: str
    texto: str


class AvisoIA(BaseModel):
    codigo: str
    variacao: str
    tipo: str = Field(description="fora_de_linha | fim_promocao | outro")
    data: str
    texto: str


class NotaIA(BaseModel):
    marcador: str
    texto: str


class PaginaIA(BaseModel):
    fornecedor: str
    numero_tabela: str
    vigencia: str
    condicoes_gerais: list[str]
    itens: list[ItemIA]
    erratas: list[ErrataIA]
    avisos: list[AvisoIA]
    notas: list[NotaIA]


def _imagem_png(pagina, resolucao: int = 150) -> str:
    buf = io.BytesIO()
    pagina.to_image(resolution=resolucao).original.save(buf, format="PNG")
    return base64.standard_b64encode(buf.getvalue()).decode()


def _ler_pagina(client, pagina, numero: int, total: int) -> PaginaIA:
    texto = pagina.extract_text() or ""
    pedido = (
        f"Página {numero} de {total}. "
        + ("Texto extraído da camada do PDF (pode ter a ordem das colunas misturada):\n" + texto
           if texto.strip() else "Esta página não tem camada de texto (é escaneada); leia pela imagem.")
    )
    resposta = client.beta.messages.parse(
        model=MODELO,
        max_tokens=16000,
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",
        system=INSTRUCOES,
        output_config={"effort": "medium"},
        output_format=PaginaIA,
        messages=[{
            "role": "user",
            "content": [
                {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": _imagem_png(pagina)}},
                {"type": "text", "text": pedido},
            ],
        }],
    )
    if resposta.stop_reason == "refusal":
        raise RuntimeError(f"O modelo recusou a página {numero}.")
    if resposta.stop_reason == "max_tokens":
        raise RuntimeError(f"Resposta cortada na página {numero}; aumente max_tokens.")
    return resposta.parsed_output


def extrair(caminho_pdf, verbose: bool = True, paginas: set[int] | None = None) -> Extracao:
    """Lê o PDF todo, ou só as `paginas` indicadas (usado pelo modo auto)."""
    import anthropic

    client = anthropic.Anthropic()
    ext = Extracao()
    with pdfplumber.open(caminho_pdf) as pdf:
        total = len(pdf.pages)
        for n, pag in enumerate(pdf.pages, start=1):
            if paginas is not None and n not in paginas:
                continue
            if verbose:
                print(f"  IA lendo página {n}/{total}...")
            r = _ler_pagina(client, pag, n, total)
            ext.fornecedor = ext.fornecedor or r.fornecedor
            ext.tabela = ext.tabela or r.numero_tabela
            ext.vigencia = ext.vigencia or r.vigencia
            ext.condicoes += [c for c in r.condicoes_gerais if c not in ext.condicoes]
            escaneada = not (pag.extract_text() or "").strip()
            for i in r.itens:
                ext.itens.append(ItemBruto(
                    codigo=i.codigo, produto=i.produto, configuracao=i.configuracao, acabamento=i.acabamento,
                    preco_texto=i.preco, preco_riscado_texto=i.preco_riscado, marcador=i.marcador,
                    medidas=i.medidas, descricao=i.descricao, pagina=n,
                    origem="ia", confianca=i.confianca,
                ))
            ext.erratas += [Errata(e.codigo, e.variacao, e.preco_corrigido, e.texto) for e in r.erratas]
            ext.avisos += [Aviso(a.codigo, a.variacao, a.tipo, a.data, a.texto) for a in r.avisos]
            ext.notas.update({nt.marcador: nt.texto for nt in r.notas})
            ext.origem_paginas[n] = "ia"
    return ext
