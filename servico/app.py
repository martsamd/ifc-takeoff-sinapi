"""
servico/app.py — O produto: cliente sobe o IFC, confere o que o modelo diz,
completa a ficha e recebe o orçamento em PDF.

Fluxo em duas telas:

  1) upload        cliente escolhe o .ifc, o estado da obra e o BDI
  2) ficha         o motor mostra os TIPOS DE PAREDE que encontrou, com
                   espessura e área lidas do modelo; o cliente só ajusta o que
                   a geometria não carrega (faces de chapisco/massa, gesso)
  3) PDF           orçamento por estado, com uma linha por tipo de parede

Rodar:
    python servico/app.py
"""
from __future__ import annotations

import shutil
import sys
import uuid
from datetime import datetime
from decimal import Decimal
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse
from fpdf import FPDF

MOTOR = Path(r"C:\Users\amdre\Dev\bim_orcamento")
sys.path.insert(0, str(MOTOR))
from analitico import orcar           # noqa: E402
from conferencia import conferir      # noqa: E402
from ficha import detectar            # noqa: E402
from precos import ESTADOS            # noqa: E402

AQUI = Path(__file__).parent
TRABALHO = AQUI / "trabalho"
TRABALHO.mkdir(exist_ok=True)

app = FastAPI(title="Orçamento a partir de IFC")

NOMES_UF = {"AC": "Acre", "AL": "Alagoas", "AM": "Amazonas", "AP": "Amapá",
            "BA": "Bahia", "CE": "Ceará", "DF": "Distrito Federal",
            "ES": "Espírito Santo", "GO": "Goiás", "MA": "Maranhão",
            "MG": "Minas Gerais", "MS": "Mato Grosso do Sul", "MT": "Mato Grosso",
            "PA": "Pará", "PB": "Paraíba", "PE": "Pernambuco", "PI": "Piauí",
            "PR": "Paraná", "RJ": "Rio de Janeiro", "RN": "Rio Grande do Norte",
            "RO": "Rondônia", "RR": "Roraima", "RS": "Rio Grande do Sul",
            "SC": "Santa Catarina", "SE": "Sergipe", "SP": "São Paulo",
            "TO": "Tocantins"}

CSS = """<style>
:root{--fg:#1b232a;--mut:#6b7785;--acc:#1f3b57;--bd:#dde3e9;--bg:#f7f9fb}
*{box-sizing:border-box}
body{margin:0;font-family:-apple-system,Segoe UI,Roboto,Arial,sans-serif;color:var(--fg);
background:var(--bg);display:flex;min-height:100vh;align-items:center;justify-content:center;
padding:24px 0}
.card{background:#fff;border:1px solid var(--bd);border-radius:14px;padding:32px;
max-width:660px;width:calc(100% - 32px);box-shadow:0 10px 40px rgba(27,35,42,.07)}
h1{font-size:21px;margin:0 0 6px}
p.sub{color:var(--mut);font-size:13.5px;line-height:1.55;margin:0 0 20px}
label{display:block;font-size:11.5px;font-weight:600;letter-spacing:.03em;
text-transform:uppercase;color:var(--acc);margin-bottom:6px}
.drop{border:2px dashed var(--bd);border-radius:10px;padding:24px 16px;text-align:center;
background:var(--bg);cursor:pointer;transition:.15s}
.drop:hover{border-color:var(--acc);background:#eef3f8}
.drop input{display:none}
.drop span{color:var(--mut);font-size:13px}
.drop strong{display:block;color:var(--acc);font-size:14px;margin-bottom:3px}
input[type=number],select{width:100%;padding:9px 11px;border:1px solid var(--bd);
border-radius:8px;font-size:14px;font-family:inherit;background:#fff}
button{width:100%;margin-top:20px;padding:13px;border:0;border-radius:9px;
background:var(--acc);color:#fff;font-size:14.5px;font-weight:600;cursor:pointer;font-family:inherit}
button:hover{background:#16283b}
.foot{margin-top:16px;font-size:11.5px;color:var(--mut);line-height:1.5}
.grp{border:1px solid var(--bd);border-radius:10px;padding:16px;margin-bottom:12px}
.grp h3{margin:0 0 3px;font-size:14.5px}
.meta{color:var(--mut);font-size:12px;margin-bottom:12px}
.grid{display:grid;grid-template-columns:1.2fr 1fr 1fr auto;gap:10px;align-items:end}
.chk{display:flex;align-items:center;gap:7px;font-size:13px;padding-bottom:8px}
.chk input{width:16px;height:16px}
.badge{display:inline-block;font-size:10.5px;padding:2px 7px;border-radius:20px;
background:#eef3f8;color:var(--acc);margin-left:6px;vertical-align:middle}
.badge.warn{background:#fdf1e7;color:#a35b17}
</style>"""

TELA_UPLOAD = """<!doctype html><html lang="pt-BR"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Orçamento a partir do modelo</title>{css}</head><body>
<div class="card">
  <h1>Orçamento a partir do seu modelo</h1>
  <p class="sub">Envie o arquivo IFC. O motor lê o que o modelo informa — tipos de
  parede, espessuras, áreas e vãos — e pede a você apenas o que a geometria não
  carrega: acabamento e gesso.</p>
  <form method="post" action="/analisar" enctype="multipart/form-data">
    <label>Modelo IFC</label>
    <div class="drop" onclick="document.getElementById('ifc').click()">
      <input type="file" id="ifc" name="arquivo" accept=".ifc" required>
      <strong>Clique para escolher o arquivo</strong>
      <span>formato .ifc (IFC2x3 ou IFC4)</span>
    </div>
    <div style="display:flex;gap:12px;margin-top:18px">
      <div style="flex:1">
        <label>Estado da obra</label>
        <select name="uf">{opcoes_uf}</select>
      </div>
      <div style="width:110px">
        <label>BDI (%)</label>
        <input type="number" name="bdi" value="25" min="0" max="60" step="1">
      </div>
    </div>
    <button>Continuar</button>
  </form>
  <div class="foot">Preços de referência SINAPI do estado selecionado. O resultado é
  orçamento preliminar e não substitui projeto executivo nem a verificação de
  engenheiro responsável.</div>
</div>
<script>
const i=document.getElementById('ifc');
i.addEventListener('change',()=>{document.querySelector('.drop span').textContent=
  i.files.length?i.files[0].name:'formato .ifc (IFC2x3 ou IFC4)';});
</script></body></html>"""

TELA_FICHA = """<!doctype html><html lang="pt-BR"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Ficha de especificação</title>{css}</head><body>
<div class="card">
  <h1>Ficha de especificação</h1>
  <p class="sub">O modelo trouxe <strong>{n_grupos} tipo(s) de parede</strong> e
  <strong>{area} m²</strong> de alvenaria. Confira o que veio do modelo e
  ajuste só o acabamento.</p>
  <form method="post" action="/gerar">
    <input type="hidden" name="token" value="{token}">
    <input type="hidden" name="uf" value="{uf}">
    <input type="hidden" name="bdi" value="{bdi}">
    {cards}
    <label style="margin-top:6px">Observação do projeto (opcional)</label>
    <input type="text" name="obs" placeholder="ex.: obra em terreno em declive"
           style="width:100%;padding:9px 11px;border:1px solid #dde3e9;border-radius:8px;
           font-size:14px;font-family:inherit">
    <button>Gerar orçamento em PDF</button>
  </form>
  <div class="foot">Referência de preço: SINAPI {uf} 06/2026 (ISD).</div>
</div></body></html>"""

CARD_GRUPO = """<div class="grp">
  <h3>{nome}<span class="badge{badge_cls}">{origem_txt}</span></h3>
  <div class="meta">{paredes} parede(s) · {area:.2f} m² · espessura {esp} ·
    {vaos_txt}</div>
  <input type="hidden" name="g{i}_nome" value="{nome}">
  <div class="grid">
    <div>
      <label>Bloco</label>
      <select name="g{i}_bloco">{opcoes_bloco}</select>
    </div>
    <div>
      <label>Chapisco</label>
      <select name="g{i}_chap">{opcoes_chap}</select>
    </div>
    <div>
      <label>Massa única</label>
      <select name="g{i}_massa">{opcoes_massa}</select>
    </div>
    <div class="chk"><input type="checkbox" name="g{i}_gesso" value="1" {gesso}>
      <span>gesso</span></div>
  </div>
</div>"""

BLOCOS = ["9x19x29", "14x19x29", "14x19x39", "19x19x39"]



TROCAS = {"—": "-", "–": "-", "·": "|", "′": "'", "″": '\"',
          "≥": ">=", "≤": "<=", "φ": "O", "₲": "G", "≈": "~",
          "“": '"', "”": '"', "’": "'", "…": "..."}


def _t(s: str) -> str:
    """As fontes padrão do PDF são Latin-1: troca o que não cabe antes de escrever."""
    for a, b in TROCAS.items():
        s = s.replace(a, b)
    return s.encode("latin-1", "replace").decode("latin-1")


def br(v: float, casas: int = 2) -> str:
    return f"{v:,.{casas}f}".replace(",", "X").replace(".", ",").replace("X", ".")


def _pdf(dados: dict, saida: Path) -> Path:
    pdf = FPDF(orientation="P", unit="mm", format="A4")
    pdf.set_auto_page_break(True, margin=15)
    pdf.add_page()

    pdf.set_fill_color(31, 59, 87)
    pdf.rect(0, 0, 210, 26, style="F")
    pdf.set_text_color(255, 255, 255)
    pdf.set_font("Helvetica", "B", 15)
    pdf.set_xy(14, 8)
    pdf.cell(0, 6, "Orçamento preliminar", ln=1)
    pdf.set_font("Helvetica", "", 9)
    pdf.set_x(14)
    pdf.cell(0, 5, "Gerado a partir do modelo IFC", ln=1)
    pdf.set_text_color(30, 30, 30)

    pdf.set_y(32)
    pdf.set_font("Helvetica", "B", 11)
    pdf.cell(0, 6, _t(dados["obra"])[:70], ln=1)
    pdf.set_font("Helvetica", "", 8.5)
    pdf.set_text_color(100, 110, 120)
    pdf.cell(0, 5, _t(f"Arquivo: {dados['arquivo']}   |   {dados['referencia']}   |   "
                      f"BDI {dados['bdi_pct']:.0f}%"), ln=1)
    pdf.cell(0, 5, f"Emitido em {datetime.now():%d/%m/%Y %H:%M}", ln=1)
    pdf.set_text_color(30, 30, 30)

    pdf.ln(3)
    larguras = (24, 96, 18, 20, 28)
    pdf.set_font("Helvetica", "B", 8)
    pdf.set_fill_color(238, 243, 248)
    for titulo, largura in zip(("ELEMENTO", "COMPOSIÇÃO", "UN", "QTD", "TOTAL"), larguras):
        pdf.cell(largura, 7, titulo, border="B",
                 align="R" if titulo in ("QTD", "TOTAL") else "L", fill=True)
    pdf.ln()

    pdf.set_font("Helvetica", "", 7.6)
    for item in dados["itens"]:
        if pdf.get_y() > 258:
            pdf.add_page()
        pdf.cell(larguras[0], 6, _t(item.get("etapa") or "")[:16])
        pdf.cell(larguras[1], 6, _t(item["descricao"])[:62])
        pdf.cell(larguras[2], 6, item["unidade"], align="C")
        pdf.cell(larguras[3], 6, br(item["quantidade"]), align="R")
        pdf.cell(larguras[4], 6, "R$ " + br(item["total"]), align="R")
        pdf.ln()

    pdf.ln(2)
    for rotulo, valor, forte in (("Custo direto", dados["total_direto"], False),
                                 (f"BDI {dados['bdi_pct']:.0f}%", dados["bdi"], False),
                                 ("TOTAL", dados["total"], True)):
        pdf.set_font("Helvetica", "B" if forte else "", 11 if forte else 9.5)
        pdf.cell(150, 7, _t(rotulo), align="R")
        pdf.cell(28, 7, "R$ " + br(valor), align="R", ln=1)

    pendencias = dados.get("pendentes") or dados.get("faltando") or []
    if pendencias:
        pdf.ln(4)
        pdf.set_font("Helvetica", "B", 8.5)
        pdf.cell(0, 5, "Pendencias - nao incluidas no total", ln=1)
        pdf.set_font("Helvetica", "", 7.5)
        for pend in pendencias[:8]:
            pdf.set_x(pdf.l_margin)
            pdf.multi_cell(0, 4, _t("- " + pend[:110]))

    pdf.ln(4)
    pdf.set_font("Helvetica", "I", 7)
    pdf.set_text_color(120, 110, 90)
    pdf.set_x(pdf.l_margin)
    pdf.multi_cell(0, 3.6, _t("Orçamento preliminar gerado a partir do modelo. Não substitui "
                              "projeto executivo, composição própria nem a conferência do "
                              "engenheiro responsável. Aço estimado por taxa; formas e "
                              "esquadrias dependem de medição específica."))
    pdf.output(str(saida))
    return saida


def _opcoes(valores, atual, rotulos=None):
    saida = []
    for v in valores:
        rot = rotulos(v) if rotulos else str(v)
        sel = " selected" if str(v) == str(atual) else ""
        saida.append(f'<option value="{v}"{sel}>{rot}</option>')
    return "".join(saida)


@app.get("/", response_class=HTMLResponse)
def form() -> str:
    opcoes = _opcoes(sorted(ESTADOS), "SP", lambda uf: f"{uf} — {NOMES_UF[uf]}")
    return TELA_UPLOAD.replace("{css}", CSS).replace("{opcoes_uf}", opcoes)


@app.post("/analisar", response_class=HTMLResponse)
async def analisar(arquivo: UploadFile = File(...), uf: str = Form("SP"),
                   bdi: float = Form(25.0)):
    if not (arquivo.filename or "").lower().endswith(".ifc"):
        raise HTTPException(400, "Envie um arquivo .ifc")

    token = uuid.uuid4().hex[:12]
    pasta = TRABALHO / token
    pasta.mkdir(parents=True, exist_ok=True)
    destino = pasta / "modelo.ifc"
    with destino.open("wb") as fh:
        shutil.copyfileobj(arquivo.file, fh)

    try:
        grupos = detectar(str(destino))
    except Exception as exc:                        # noqa: BLE001
        raise HTTPException(400, f"Não consegui ler o modelo: {str(exc)[:120]}")

    if not grupos:
        raise HTTPException(422, "O modelo não tem parede. Envie um IFC com alvenaria.")

    cards = []
    for i, g in enumerate(grupos):
        if g.origem_espessura == "material":
            origem_txt, classe = "espessura do modelo", ""
        elif g.origem_espessura == "ficha":
            origem_txt, classe = "definido na ficha", " warn"
        else:
            origem_txt, classe = "espessura não informada", " warn"

        vaos = []
        if g.vaos_detectados:
            vaos.append(f"{g.vaos_detectados} vão(s) medido(s)")
        if g.vaos_presumidos:
            vaos.append(f"{g.vaos_presumidos} presumido(s)")
        vaos_txt = ", ".join(vaos) if vaos else "sem vão"

        cards.append(CARD_GRUPO.format(
            i=i, nome=g.nome, paredes=g.paredes, area=g.area_bruta,
            esp=f"{g.espessura_cm:.0f} cm" if g.espessura_cm else "não informada",
            origem_txt=origem_txt, badge_cls=classe, vaos_txt=vaos_txt,
            opcoes_bloco=_opcoes(BLOCOS, g.bloco),
            opcoes_chap=_opcoes([0, 1, 2], g.acabamento["chapisco"],
                                lambda v: {0: "sem chapisco", 1: "1 face", 2: "2 faces"}[v]),
            opcoes_massa=_opcoes([0, 1, 2], g.acabamento["massa"],
                                 lambda v: {0: "sem massa", 1: "1 face", 2: "2 faces"}[v]),
            gesso="checked" if g.acabamento.get("gesso") else ""))

    return (TELA_FICHA.replace("{css}", CSS)
            .replace("{n_grupos}", str(len(grupos)))
            .replace("{area}", f"{sum(g.area_bruta for g in grupos):.2f}")
            .replace("{token}", token).replace("{uf}", uf.upper())
            .replace("{bdi}", str(bdi)).replace("{cards}", "".join(cards)))


@app.post("/gerar")
async def gerar(request: Request):
    form = await request.form()
    token = str(form.get("token", ""))
    uf = str(form.get("uf", "SP")).upper()
    bdi = float(form.get("bdi", 25))

    modelo = TRABALHO / token / "modelo.ifc"
    if not token or not modelo.exists():
        raise HTTPException(404, "Sessão expirada. Envie o modelo novamente.")

    # a ficha vem como g0_bloco, g0_chap, g0_massa, g0_gesso, g1_... (n por tipo)
    ficha = {"paredes": {}}
    i = 0
    while f"g{i}_nome" in form:
        nome = str(form[f"g{i}_nome"])
        ficha["paredes"][nome] = {
            "bloco": str(form.get(f"g{i}_bloco", "14x19x29")),
            "chapisco": int(form.get(f"g{i}_chap", 2)),
            "massa": int(form.get(f"g{i}_massa", 2)),
            "gesso": form.get(f"g{i}_gesso") == "1",
        }
        i += 1

    # A conferência roda ANTES do orçamento e não é opcional: é o que impede o
    # serviço de entregar um PDF bonito para um modelo que perdeu a estrutura,
    # as aberturas ou o tipo de parede no export. Um total errado com cara de
    # certo custa mais caro que uma recusa.
    conf = conferir(str(modelo))
    if conf["bloqueia"]:
        motivos = " | ".join(f"{a['codigo']}: {a['achado']}"
                             for a in conf["achados"] if a["nivel"] == "BLOQUEIA")
        raise HTTPException(
            422, f"Não orcei: o modelo não tem o que o orçamento precisa. {motivos}")

    try:
        dados = orcar(str(modelo), uf, Decimal(str(max(0, min(60, bdi)))), ficha)
    except Exception as exc:                        # noqa: BLE001
        raise HTTPException(400, f"Não consegui orçar: {str(exc)[:120]}")

    if not dados["itens"]:
        raise HTTPException(422, "O modelo não tem elementos com composição mapeada.")

    # alerta não bloqueia, mas tem que sair escrito no PDF que o cliente recebe
    for a in conf["achados"]:
        if a["nivel"] == "ALERTA":
            dados.setdefault("pendentes", []).append(
                f"RESSALVA {a['codigo']}: {a['achado']} — {a['acao']}")

    saida = _pdf(dados, modelo.parent / "orcamento.pdf")
    nome = f"orcamento_{uf}_{datetime.now():%Y%m%d_%H%M}.pdf"
    return FileResponse(str(saida), media_type="application/pdf", filename=nome)


if __name__ == "__main__":
    import uvicorn
    print("Serviço em http://127.0.0.1:8000")
    uvicorn.run(app, host="127.0.0.1", port=8000, log_level="warning")
