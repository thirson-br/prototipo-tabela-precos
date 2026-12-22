"""TESTE COM IA SIMULADA (não chama a API).

Substitui a resposta do modelo por uma resposta fabricada a partir do gabarito
de leitura (o que o leitor local extraiu do PDF de exemplo) para testar o
caminho do modo IA: conversão da resposta, regras, contagem de preços e planilha.

Cenário 1: a "IA" devolve todas as linhas  -> espera 104 de 104 e nenhuma pendência.
Cenário 2: a "IA" esquece uma linha        -> espera pendência e tabela INCOMPLETA.

Uso (na pasta prototipo):  py testes/teste_ia_simulada.py
"""
import os
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))
os.chdir(RAIZ)
os.environ.setdefault("ANTHROPIC_API_KEY", "teste-simulado-sem-chamada")

import extrair_precos  # noqa: E402
import extrator_ia  # noqa: E402
import extrator_local  # noqa: E402
from extrator_ia import AvisoIA, ErrataIA, ItemIA, NotaIA, PaginaIA  # noqa: E402
from regras import processar  # noqa: E402

PDF = "entrada/tabela_exemplo.pdf"
base = extrator_local.extrair(PDF)
PAG_ERRATAS = 4


def resposta_simulada(pular: tuple | None):
    def _ler_pagina(client, pagina, numero, total):
        itens = [
            ItemIA(codigo=i.codigo, produto=i.produto, configuracao=i.configuracao, acabamento=i.acabamento,
                   preco=i.preco_texto, preco_riscado=i.preco_riscado_texto, marcador=i.marcador,
                   medidas=i.medidas, descricao=i.descricao, confianca=0.95)
            for i in base.itens if i.pagina == numero and (i.codigo, i.acabamento) != pular
        ]
        extras = numero == PAG_ERRATAS
        return PaginaIA(
            fornecedor=base.fornecedor, numero_tabela=base.tabela, vigencia=base.vigencia,
            condicoes_gerais=base.condicoes if numero == 1 else [], itens=itens,
            erratas=[ErrataIA(codigo=e.codigo, variacao=e.variacao, preco_corrigido=e.preco_texto, texto=e.texto)
                     for e in base.erratas] if extras else [],
            avisos=[AvisoIA(codigo=a.codigo, variacao=a.variacao, tipo=a.tipo, data=a.data, texto=a.texto)
                    for a in base.avisos] if extras else [],
            notas=[NotaIA(marcador=k, texto=v) for k, v in base.notas.items()] if extras else [],
        )
    return _ler_pagina


def rodar(pular):
    extrator_ia._ler_pagina = resposta_simulada(pular)
    ext, avisos = extrair_precos.extrair(PDF, "ia")
    linhas, pend = processar(ext)
    return ext, avisos, linhas


falhas = 0
ext, avisos, linhas = rodar(None)
from exportar import exportar  # noqa: E402
import subprocess  # noqa: E402
linhas, pend = processar(ext)
exportar(ext, linhas, pend, "saida/teste_ia_simulada.xlsx", "ia (SIMULADA)")
aval = subprocess.run([sys.executable, "avaliar.py", "saida/teste_ia_simulada.xlsx"], capture_output=True, text=True).stdout
precos_ok = "Preço final correto .. 104/104" in aval
print("  avaliar.py na saída simulada:", [l for l in aval.splitlines() if "Preço final" in l])
ok1 = len(linhas) == 104 and not avisos and not ext.paginas_nao_reconhecidas() and precos_ok
print(f"Cenário 1 (IA devolve tudo): {len(linhas)} linhas, pendências: {avisos or 'nenhuma'} -> {'OK' if ok1 else 'FALHOU'}")
falhas += not ok1

ext, avisos, linhas = rodar(("PER-01", "Grade 3"))
ok2 = len(linhas) == 103 and ext.paginas_nao_reconhecidas() == [3] and any("Página 3" in a for a in avisos)
print(f"Cenário 2 (IA esquece PER-01 Grade 3): {len(linhas)} linhas, pendências: {avisos} -> {'OK' if ok2 else 'FALHOU'}")
falhas += not ok2

print("Resultado:", "todos os cenários passaram" if not falhas else f"{falhas} cenário(s) falharam")
sys.exit(1 if falhas else 0)
