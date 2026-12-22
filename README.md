# Protótipo: tabela de preços em PDF → planilha conferível

Lê a tabela de preços do fornecedor (PDF) e gera uma planilha com **produto, variação e preço**,
já separando o que pode subir direto do que precisa de uma pessoa olhar.

```
PDF ──► leitor local (layouts já conhecidos) ──┐
   └──► página não reconhecida ──► IA ─────────┼──► regras e validações ──► planilha .xlsx
        (sem IA disponível: fica "NÃO LIDA" e   │    erratas, promoções,      Resumo · Preços ·
         a tabela sai marcada como incompleta)  │    preços fora do padrão     Revisar · Condições
```

**Formatos diferentes.** Cada fornecedor manda num formato, e o formato muda. Quem lida com
formato novo é a IA, não o leitor local. O leitor local só conhece os dois layouts do PDF de
exemplo; ele existe para a demo rodar sem chave e como "rota barata" para fornecedores cujo
layout já é conhecido. Para nunca falhar em silêncio, ele conta quantos preços existem em cada
página e quantos conseguiu extrair: se não bate, a página vai para a IA (modo `auto`) ou, sem IA,
fica marcada "NÃO LIDA" e a planilha diz "INCOMPLETA: não publicar". O mesmo vale para textos de
errata ou promoção escritos de um jeito que as regras não entendem: viram pendência para a pessoa.

## O que lê o PDF no protótipo (IA ou não)

| Parte | O que é | Usa IA? |
|---|---|---|
| Leitor local (`extrator_local.py`) | Leitor fixo: lê a camada de texto do PDF (pdfplumber) com regras escritas para os dois layouts do exemplo. Existe só para a demonstração rodar sem chave de API | Não |
| Tesseract | Programa de OCR (reconhecimento de texto em imagem) que lê a página 5, que é escaneada | Não |
| Modo IA (`extrator_ia.py`) | Código real que envia cada página ao Claude e recebe os dados em formato fixo | Sim, mas **não foi testado contra a API real** |
| Regras e validações (`regras.py`) | Erratas, promoções, padrão de preço, cobertura; iguais para qualquer leitura | Não |

O resultado do PDF de exemplo (104 de 104 preços corretos) vem do **leitor local + Tesseract, sem IA**.
No desenho da solução, quem lê é a IA (inclusive páginas escaneadas), e **não existe um leitor por layout**:
com 50 layouts, continua sendo um único programa. O leitor fixo e o Tesseract fazem o papel da IA aqui
só para a demonstração rodar sem chave. No modo automático, uma página que o leitor fixo não reconhece
vai para a IA ou fica pendente; nada se perde em silêncio. O caminho do modo IA foi testado com uma **resposta simulada**
(`testes/teste_ia_simulada.py`), que não chama a API.

## Pré-requisitos e instalação (Windows)

| # | Passo | Obrigatório? |
|---|---|---|
| 1 | **Python 3.10 ou mais novo** ([python.org/downloads](https://www.python.org/downloads/)). Na primeira tela do instalador, marque **"Add python.exe to PATH"**. | Sim |
| 2 | **Tesseract OCR**, para a página escaneada: instalador do [UB Mannheim](https://github.com/UB-Mannheim/tesseract/wiki). Em *Additional language data*, marque **Portuguese**. Pode instalar só para o seu usuário ou para todos: o programa procura nos dois lugares. | Recomendado |
| 3 | Descompactar o zip, abrir a pasta `prototipo`, digitar `cmd` na barra de endereço do Explorer e apertar Enter. | Sim |
| 4 | `py -m pip install -r requirements.txt` | Sim |
| 5 | `py verificar_ambiente.py` (confere tudo acima e diz o que falta) | Recomendado |
| 6 | `py extrair_precos.py entrada\tabela_exemplo.pdf` | Sim |

O resultado esperado no passo 6 é `104 linhas: 90 OK, 12 atenção, 2 para revisar`, e a planilha
sai em `saida\tabela_exemplo.xlsx`. Para conferir contra o gabarito: `py avaliar.py saida\tabela_exemplo.xlsx`.

**Onde o programa procura o Tesseract:** no PATH, em `C:\Program Files\Tesseract-OCR`
(instalação para todos os usuários) e em `%LOCALAPPDATA%\Programs\Tesseract-OCR`
(instalação só para o seu usuário, ex.: `C:\Users\<você>\AppData\Local\Programs\Tesseract-OCR`).
Se estiver em outra pasta: `set TESSERACT_CMD=C:\caminho\tesseract.exe` antes de rodar.

**Sem o Tesseract** o programa roda do mesmo jeito: só a página 5 (escaneada) fica "não lida" e a
planilha sai marcada como incompleta.

**Aviso do Windows ao instalar o Tesseract** ("O Windows protegeu o computador"): o instalador é
open source e não tem assinatura digital paga. Clique em "Mais informações" e "Executar assim mesmo".

## Como rodar

```bash
pip install -r requirements.txt
# Tesseract (OCR da página escaneada no leitor local):
#   Ubuntu: sudo apt install tesseract-ocr tesseract-ocr-por   ·   macOS: brew install tesseract tesseract-lang

python extrair_precos.py entrada/tabela_exemplo.pdf              # modo auto (padrão)
python avaliar.py saida/tabela_exemplo.xlsx                      # compara com o gabarito

# formato diferente (PDF fictício de outro fornecedor, gerado por testes/gerar_formato_diferente.py)
python extrair_precos.py entrada/tabela_formato_diferente.pdf
```

| Modo | O que faz | Precisa de chave? |
|---|---|---|
| `auto` (padrão) | Leitor local onde ele reconhece; o resto vai para a IA | Só se houver página em formato novo |
| `local` | Só o leitor local; páginas desconhecidas ficam "NÃO LIDA" | Não |
| `ia` | A IA lê todas as páginas | Sim |

Credencial para a IA (Claude): `ant auth login` ou `export ANTHROPIC_API_KEY=...`.

Comparar com a tabela anterior aprovada (dispara revisão se um preço mudar mais de 15%):

```bash
python extrair_precos.py tabela_27.pdf --anterior aprovada_tabela_26.csv   # colunas: codigo,variacao,preco
```

## Resultado no PDF de exemplo (sem IA)

```
104 linhas: 90 OK, 12 atenção, 2 para revisar
Cobertura 104/104 · Preço final correto 104/104 · Armadilhas na revisão 2/2 · Carga de revisão 2%
```

| Armadilha no PDF | O que o protótipo faz |
|---|---|
| JAT-02 Grade 2 impresso R$ 1.389,00 (vizinhos ~13 mil) | **REVISAR**: fora do padrão da grade (-90%), sugere ~R$ 13.810 |
| Errata: Cambará couro vale R$ 7.940, não 7.490 | Aplica a errata e registra o valor impresso (ATENÇÃO) |
| Alecrim 65 Freijó: R$ 1.650 riscado, R$ 1.390 promo | Preço = 1.390, preço cheio = 1.650, validade 31/01/2027 |
| Página 5 escaneada (sem texto) | OCR com limpeza da imagem; linhas marcadas como "lido por OCR" |
| Nome do produto só na 1ª linha (JAT-02, IPE-03...) | Herda o nome, inclusive quando a tabela continua na página seguinte |
| "sob consulta" e "—" | Não viram preço zero: disponibilidade "sob consulta" / "indisponível" |
| Travertino "R$ 2.350" sem centavos | **REVISAR**: formato fora do padrão |
| Matriz (produto × grade) e lista em duas colunas | Uma linha por variação nos dois layouts |
| Travertino sai de linha em 31/03/2027 | Aviso na linha |

## A planilha

* **Resumo**: fornecedor, vigência, totais por status.
* **Preços**: todas as linhas, com status (OK / ATENÇÃO / REVISAR), valor impresso, página e motivo.
* **Revisar**: fila da pessoa, com colunas *Decisão* (Aprovar/Corrigir/Excluir) e *Preço corrigido*.
* **Condições**: condições gerais, erratas, avisos e notas de rodapé.

## Arquivos

| Arquivo | Papel |
|---|---|
| `extrair_precos.py` | Linha de comando e modo auto (decide o que vai para a IA) |
| `extrator_local.py` | Leitor sem IA para os layouts conhecidos + rede de segurança (contagem de preços) |
| `extrator_ia.py` | Extração com Claude (`claude-opus-5-5`, visão + saída estruturada) |
| `regras.py` | Normalização, erratas, promoções e validações (igual para os dois modos) |
| `exportar.py` | Gera o .xlsx |
| `verificar_ambiente.py` | Confere Python, bibliotecas, Tesseract e idioma antes de rodar |
| `gabarito.csv` / `avaliar.py` | Gabarito transcrito à mão e medição de acurácia |
| `testes/teste_ia_simulada.py` | Testa o caminho do modo IA com uma resposta simulada (não chama a API): 104 de 104, e uma linha esquecida pela "IA" trava a tabela |
| `testes/gerar_formato_diferente.py` | Gera um PDF fictício com uma página em formato novo e outra em formato conhecido |

## O que acontece com um formato novo

No `entrada/tabela_formato_diferente.pdf` (sem chave de API):

```
Página 1: formato não reconhecido pelo leitor local (6 preços na página, 0 extraídos).
          A IA não pôde ser usada (sem credencial); a página precisa ser lida pela IA ou digitada pela pessoa.
ATENÇÃO: a tabela NÃO está completa até as páginas acima serem lidas. Não publicar.
```

A página 2, que está no layout conhecido, é lida normalmente (10 linhas). Com credencial, a
página 1 vai para a IA e passa pelas mesmas regras e validações.

## Por que não escrever um leitor por fornecedor

O leitor local foi escrito olhando este PDF. Fazer um desses para cada fornecedor, e mantê-lo a cada
mudança de layout, é exatamente o custo que a solução quer evitar. Por isso a IA é o caminho para
formatos novos: ela só *transcreve* o que está impresso (não corrige nada), e as correções e
validações continuam em código (`regras.py`), auditáveis e iguais para todos os fornecedores.
As validações (padrão de preço entre acabamentos, mudança contra a tabela anterior, formato,
confiança, duplicados) não dependem de layout.

Observação honesta: o modo IA foi testado até a montagem da chamada, mas não rodou contra a API
neste ambiente (sem credencial). Rode `python avaliar.py` na saída dele para medir.
