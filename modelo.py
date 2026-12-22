"""Estruturas de dados compartilhadas pelos extratores, pelas regras e pela exportação."""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class ItemBruto:
    """Uma linha "como impressa": cada extrator (local ou IA) devolve isto.

    Nada aqui é corrigido. O preço vem como texto, exatamente como aparece no PDF.
    """

    codigo: str
    produto: str
    preco_texto: str
    pagina: int
    configuracao: str = ""  # ex.: "3 lugares", "Módulo de canto"
    acabamento: str = ""  # ex.: "Grade 2", "Couro", "Freijó, tecido Grade 1"
    descricao: str = ""
    medidas: str = ""
    preco_riscado_texto: str = ""  # preço "de" riscado (promoção)
    marcador: str = ""  # ex.: "*" que liga o item a uma nota de rodapé
    origem: str = "texto"  # texto | ocr | ia
    confianca: float = 1.0  # 0 a 1 (OCR ou IA)

    @property
    def variacao(self) -> str:
        partes = [self.configuracao if self.configuracao.lower() != "única" else "", self.acabamento]
        return " · ".join(p for p in partes if p)


@dataclass
class Errata:
    codigo: str
    variacao: str
    preco_texto: str
    texto: str


@dataclass
class Aviso:
    """Regra com data: fim de promoção, saída de linha etc."""

    codigo: str
    variacao: str
    tipo: str  # fora_de_linha | fim_promocao | outro
    data: str
    texto: str


@dataclass
class Extracao:
    fornecedor: str = ""
    tabela: str = ""
    vigencia: str = ""
    itens: list[ItemBruto] = field(default_factory=list)
    erratas: list[Errata] = field(default_factory=list)
    avisos: list[Aviso] = field(default_factory=list)
    notas: dict[str, str] = field(default_factory=dict)  # marcador -> texto da nota
    condicoes: list[str] = field(default_factory=list)
    # Rede de segurança: página -> (preços vistos no PDF, preços extraídos)
    cobertura: dict[int, tuple[int, int]] = field(default_factory=dict)
    origem_paginas: dict[int, str] = field(default_factory=dict)  # página -> local | ocr | ia
    nao_interpretado: list[str] = field(default_factory=list)  # trechos que pedem leitura humana

    def paginas_nao_reconhecidas(self) -> list[int]:
        return [p for p, (vistos, extraidos) in sorted(self.cobertura.items()) if vistos != extraidos]


@dataclass
class LinhaFinal:
    codigo: str
    produto: str
    configuracao: str
    acabamento: str
    variacao: str
    preco: float | None
    disponibilidade: str  # disponível | sob consulta | indisponível
    pagina: int
    descricao: str = ""
    medidas: str = ""
    preco_impresso: str = ""
    preco_cheio: float | None = None
    validade_promocao: str = ""
    origem: str = "texto"
    confianca: float = 1.0
    status: str = "OK"  # OK | ATENÇÃO | REVISAR
    motivos: list[str] = field(default_factory=list)

    def marcar(self, nivel: str, motivo: str) -> None:
        ordem = {"OK": 0, "ATENÇÃO": 1, "REVISAR": 2}
        if ordem[nivel] > ordem[self.status]:
            self.status = nivel
        self.motivos.append(motivo)
