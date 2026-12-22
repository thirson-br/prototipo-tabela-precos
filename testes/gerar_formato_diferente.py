"""Gera um PDF fictício de outro fornecedor, num formato que o leitor local não conhece.

Página 1: layout novo (colunas "Ref.", "Modelo", "Revestimento", "Valor"), sem a palavra "Código".
Página 2: o mesmo layout em matriz do exemplo (que o leitor local conhece).
Serve para mostrar o que acontece quando o formato muda.
"""
import sys

from reportlab.lib.pagesizes import A4, landscape
from reportlab.pdfgen import canvas

saida = sys.argv[1] if len(sys.argv) > 1 else "entrada/tabela_formato_diferente.pdf"
c = canvas.Canvas(saida, pagesize=A4)
c.setTitle("Tabela fictícia de teste - Fornecedor Exemplo B")
w, h = A4

c.setFont("Helvetica-Bold", 14)
c.drawString(40, h - 50, "Fornecedor Exemplo B - Lista de preços Janeiro/2027 (fictícia)")
c.setFont("Helvetica", 9)
c.drawString(40, h - 66, "Valores unitários em reais. Documento de teste, sem relação com fornecedor real.")
y = h - 110
c.setFont("Helvetica-Bold", 9)
for x, t in ((40, "Ref."), (100, "Modelo"), (290, "Revestimento"), (470, "Valor")):
    c.drawString(x, y, t)
c.setFont("Helvetica", 9)
linhas = [
    ("B-101", "Sofá Arpoador 3L", "Linho", "8.420,00"),
    ("B-101", "Sofá Arpoador 3L", "Veludo", "9.180,00"),
    ("B-102", "Poltrona Leme", "Linho", "3.250,00"),
    ("B-102", "Poltrona Leme", "Couro", "4.990,00"),
    ("B-103", "Mesa Urca 160", "Carvalho", "5.600,00"),
    ("B-103", "Mesa Urca 160", "Laca branca", "5.150,00"),
]
for ref, mod, rev, val in linhas:
    y -= 18
    c.drawString(40, y, ref)
    c.drawString(100, y, mod)
    c.drawString(290, y, rev)
    c.drawRightString(520, y, val)
c.showPage()

c.setPageSize(landscape(A4))
W, H = landscape(A4)
c.setFont("Helvetica-Bold", 12)
c.drawString(36, H - 50, "Estofados (mesmo layout em matriz do exemplo)")
cols = [(37, "Código"), (95, "Produto"), (255, "Configuração"), (375, "Medidas (cm)"),
        (493, "Grade 1"), (563, "Grade 2"), (633, "Grade 3"), (703, "Grade 4"), (780, "Couro")]
c.setFont("Helvetica-Bold", 8.5)
for x, t in cols:
    c.drawString(x, H - 100, t)
c.setFont("Helvetica", 8.5)
dados = [("B-201", "Sofá Vidigal", "2 lugares", "170 × 90 × 80", ["7.900,00", "8.430,00", "9.280,00", "9.910,00", "12.740,00"]),
         ("B-202", "", "3 lugares", "210 × 90 × 80", ["9.950,00", "10.620,00", "11.700,00", "12.490,00", "16.050,00"])]
y = H - 125
for cod, prod, conf, med, precos in dados:
    c.drawString(37, y, cod)
    c.drawString(95, y, prod)
    c.drawString(255, y, conf)
    c.drawString(375, y, med)
    for (x, _), p in zip(cols[4:], precos):
        c.drawRightString(x + 30, y, p)
    y -= 30
c.showPage()
c.save()
print(saida)
