"""
orcamento_projeto3.py — Orçamento preliminar do Projeto Casa Bela (3 pavimentos).

Fonte dos dados: as 8 pranchas em PDF do projeto. As ÁREAS dos ambientes foram
lidas do texto vetorial das pranchas — são medição do projeto, não chute.
Não existe modelo 3D, então tudo que depende de peça (alvenaria por parede,
vão por vão, madeiramento) é estimado por taxa e aparece marcado como TAXA.

Dois âncoras independentes, para nenhum número andar solto:
  1. CUB/SP R1-N (SindusCon-SP, set/2026): R$ 2.690,33/m²
  2. Estimativa por elemento, com preços SINAPI SP 06/2026 conferidos
"""
from __future__ import annotations

import json
from decimal import Decimal
from pathlib import Path

AQUI = Path(__file__).parent

# ---------------------------------------------------------------- áreas medidas
PAVIMENTOS = {
    "1º Pavimento": {
        "Escada": 6.678, "Churrasqueira": 15.000, "Sala de estar": 20.700,
        "Circulação": 5.303, "Sala de jantar": 13.928, "Garagem": 15.150,
        "Cozinha": 10.553, "Lavanderia": 7.500, "Lavabo": 3.900,
    },
    "2º Pavimento": {
        "Escada": 6.689, "Dormitório 1": 9.450, "W.C. social": 4.200,
        "Closet": 12.943, "Circulação": 6.468, "W.C. suíte": 3.444,
        "Suíte 1": 15.865, "Dormitório 2": 14.700, "Varanda 1": 7.500,
        "Varanda 2": 22.950,
    },
    "3º Pavimento": {"Escada": 6.993, "Sala de TV": 23.416},
}

VARANDAS = {"Varanda 1", "Varanda 2"}
AREA_VARANDA = sum(v for a in PAVIMENTOS.values() for k, v in a.items() if k in VARANDAS)
AREA_UTIL = sum(sum(a.values()) for a in PAVIMENTOS.values())
AREA_CONSTRUIDA = AREA_UTIL - AREA_VARANDA          # varanda não conta como área coberta
AREA_COBERTURA = 104.209                            # laje de cobertura ~ área do 2º pav.

# ------------------------------------------------------- preços SINAPI conferidos
SINAPI = {
    "concreto_laje": ("103675", 639.93, "m3",
                      "CONCRETAGEM DE VIGAS E LAJES FCK=25 MPA, LAJES MACIÇAS, BOMBA"),
    "aco": ("92765", 8.54, "kg", "ARMAÇÃO DE PILAR OU VIGA CA-50, CORTE E DOBRA"),
    "alvenaria": ("103346", 97.05, "m2", "ALVENARIA DE VEDAÇÃO BLOCO CERÂMICO 14 CM"),
    "forma": ("92419", 101.34, "m2", "FÔRMA DE PILAR, MONTAGEM E DESMONTAGEM"),
}

# taxas de projeto (premissas, marcadas como TAXA no relatório)
CONCRETO_M3_M2 = 0.15          # m³ de concreto por m² de laje
ACO_KG_M3 = 90                 # kg de aço por m³ de concreto
ALVENARIA_M2_M2 = 2.5          # m² de parede por m² de piso
FORMA_M2_M2 = 1.10             # m² de forma por m² de laje

CUB_SP_M2 = Decimal("2690.33")  # SindusCon-SP, R1-N, set/2026
BDI_PCT = Decimal("25")


def levantar() -> dict:
    area_laje = AREA_CONSTRUIDA + AREA_COBERTURA
    concreto = area_laje * CONCRETO_M3_M2
    aco = concreto * ACO_KG_M3
    alvenaria = AREA_CONSTRUIDA * ALVENARIA_M2_M2
    forma = area_laje * FORMA_M2_M2

    itens = [
        ("Estrutura", "Concreto fck 25 MPa (lajes, vigas e pilares)", "103675", "m3",
         concreto, SINAPI["concreto_laje"][1], "volume estimado"),
        ("Estrutura", "Aço CA-50, corte, dobra e montagem", "92765", "kg",
         aco, SINAPI["aco"][1], "90 kg/m³ (taxa)"),
        ("Estrutura", "Forma de madeira, montagem e desmontagem", "92419", "m2",
         forma, SINAPI["forma"][1], "1,10 m²/m² de laje"),
        ("Vedação", "Alvenaria de bloco cerâmico 14 cm", "103346", "m2",
         alvenaria, SINAPI["alvenaria"][1], "2,5 m²/m² de piso"),
    ]
    linhas = []
    for etapa, desc, cod, un, qtd, preco, obs in itens:
        linhas.append({"etapa": etapa, "descricao": desc, "codigo": cod, "unidade": un,
                       "quantidade": round(qtd, 2), "preco": preco,
                       "total": round(qtd * preco, 2), "base": obs})
    custo_nucleo = sum(Decimal(str(l["total"])) for l in linhas)

    cub_total = (Decimal(str(AREA_CONSTRUIDA)) * CUB_SP_M2).quantize(Decimal("0.01"))
    cub_bdi = (cub_total * (1 + BDI_PCT / 100)).quantize(Decimal("0.01"))

    return {
        "pavimentos": PAVIMENTOS, "area_util": round(AREA_UTIL, 2),
        "area_varanda": round(AREA_VARANDA, 2), "area_construida": round(AREA_CONSTRUIDA, 2),
        "area_cobertura": AREA_COBERTURA, "area_laje": round(area_laje, 2),
        "linhas": linhas, "custo_nucleo": float(custo_nucleo),
        "cub_m2": float(CUB_SP_M2), "cub_total": float(cub_total),
        "cub_com_bdi": float(cub_bdi), "bdi_pct": float(BDI_PCT),
    }


def br(v, casas=2):
    return f"{v:,.{casas}f}".replace(",", "X").replace(".", ",").replace("X", ".")


def html(o: dict) -> str:
    pavs = ""
    for nome, amb in o["pavimentos"].items():
        total = sum(amb.values())
        linhas = "".join(
            f"<tr><td>{k}</td><td class='n'>{br(v)}</td></tr>"
            for k, v in sorted(amb.items(), key=lambda x: -x[1]))
        pavs += (f"<div class='col'><h3>{nome}</h3><table class='amb'>{linhas}"
                 f"<tr class='tot'><td>Subtotal</td><td class='n'>{br(total)}</td></tr>"
                 f"</table></div>")

    itens = "".join(
        f"<tr><td>{l['etapa']}</td><td class='d'>{l['descricao']}</td>"
        f"<td class='c'>{l['codigo']}</td><td class='c'>{l['unidade']}</td>"
        f"<td class='n'>{br(l['quantidade'])}</td><td class='n'>{br(l['preco'])}</td>"
        f"<td class='n'>{br(l['total'])}</td><td class='d'>{l['base']}</td></tr>"
        for l in o["linhas"])

    return f"""<!doctype html><html><head><meta charset="utf-8"><style>
@page {{ size: A4; margin: 14mm 12mm; }}
body {{ font-family: 'Segoe UI', Arial, sans-serif; font-size: 9.5px; color: #1a1a1a; }}
h1 {{ font-size: 16px; margin: 0 0 2px; }}
h2 {{ font-size: 11px; margin: 14px 0 5px; color: #1f3b57; text-transform: uppercase;
      letter-spacing: .4px; border-bottom: 1px solid #d8dee4; padding-bottom: 3px; }}
h3 {{ font-size: 10px; margin: 0 0 4px; color: #1f3b57; }}
.sub {{ color: #666; font-size: 9px; margin-bottom: 10px; }}
.cols {{ display: flex; gap: 10px; }}
.col {{ flex: 1; }}
table {{ width: 100%; border-collapse: collapse; }}
table.amb td {{ padding: 2.5px 3px; border-bottom: 1px solid #eee; }}
table.amb tr.tot td {{ font-weight: 600; border-top: 1px solid #999; border-bottom: none; }}
table.itens th {{ background: #1f3b57; color: #fff; font-size: 8px; padding: 5px 4px;
                  text-align: left; }}
table.itens td {{ padding: 4px; border-bottom: 1px solid #e6e6e6; vertical-align: top; }}
table.itens tr:nth-child(even) td {{ background: #f7f9fb; }}
td.n {{ text-align: right; white-space: nowrap; }}
td.c {{ text-align: center; font-size: 8.5px; }}
td.d {{ font-size: 8px; }}
.kpis {{ display: flex; gap: 8px; margin: 8px 0 4px; }}
.kpi {{ flex: 1; background: #f2f5f8; border-left: 3px solid #1f3b57; padding: 6px 8px; }}
.kpi b {{ display: block; font-size: 13px; color: #1f3b57; }}
.kpi span {{ font-size: 8px; color: #666; }}
.tabela-tot {{ width: 62%; margin-left: 38%; margin-top: 8px; }}
.tabela-tot td {{ border: none; padding: 3px 4px; }}
.tabela-tot .lbl {{ text-align: right; color: #444; }}
.tabela-tot .val {{ text-align: right; font-weight: 600; }}
.tabela-tot .grande td {{ font-size: 12px; border-top: 2px solid #1f3b57; padding-top: 5px; }}
.aviso {{ margin-top: 10px; font-size: 8px; color: #7a4a00; background: #fff8e8;
          border-left: 3px solid #e0a800; padding: 7px 9px; }}
.aviso ul {{ margin: 3px 0 0 13px; padding: 0; }}
</style></head><body>
<h1>Orçamento preliminar — Projeto Casa Bela</h1>
<div class="sub">3 pavimentos · Assunção de dados: pranchas 01 a 08 do projeto ·
Áreas lidas do projeto · Preços SINAPI SP 06/2026 e CUB/SP set/2026</div>

<h2>1. Levantamento de áreas</h2>
<div class="cols">{pavs}</div>
<div class="kpis">
  <div class="kpi"><b>{br(o['area_util'])} m²</b><span>área bruta somada (com varandas)</span></div>
  <div class="kpi"><b>{br(o['area_varanda'])} m²</b><span>varandas</span></div>
  <div class="kpi"><b>{br(o['area_construida'])} m²</b><span>área construída</span></div>
  <div class="kpi"><b>{br(o['area_laje'])} m²</b><span>laje + cobertura</span></div>
</div>

<h2>2. Núcleo estrutural e vedação — preços SINAPI conferidos</h2>
<table class="itens"><thead><tr><th>Etapa</th><th>Composição</th><th>Cód.</th><th>Un</th>
<th style="text-align:right">Qtd</th><th style="text-align:right">Preço</th>
<th style="text-align:right">Total</th><th>Base da quantidade</th></tr></thead>
<tbody>{itens}</tbody></table>
<table class="tabela-tot">
<tr><td class="lbl">Núcleo (estrutura + alvenaria)</td><td class="val">R$ {br(o['custo_nucleo'])}</td></tr>
</table>

<h2>3. Estimativa global pelo CUB</h2>
<table class="tabela-tot">
<tr><td class="lbl">Área construída</td><td class="val">{br(o['area_construida'])} m²</td></tr>
<tr><td class="lbl">CUB/SP R1-N (set/2026)</td><td class="val">R$ {br(o['cub_m2'])}/m²</td></tr>
<tr><td class="lbl">Custo base CUB</td><td class="val">R$ {br(o['cub_total'])}</td></tr>
<tr><td class="lbl">Com BDI {o['bdi_pct']:.0f}%</td><td class="val">R$ {br(o['cub_com_bdi'])}</td></tr>
<tr class="grande"><td class="lbl"><b>Faixa de custo</b></td>
<td class="val">R$ {br(o['cub_total'])} a {br(o['cub_com_bdi'])}</td></tr>
</table>

<div class="aviso"><b>Premissas — leia antes de usar o número:</b><ul>
<li>As áreas dos ambientes são <b>medição do projeto</b>, lidas do texto das pranchas.</li>
<li>Quantidades de concreto, aço, forma e alvenaria são <b>taxas de projeto</b>
(0,15 m³/m², 90 kg/m³, 1,10 m²/m², 2,5 m²/m²), não medição peça por peça.</li>
<li>O CUB inclui materiais e mão de obra das etapas básicas. <b>Não inclui</b>
projetos, ART, fundação profunda, paisagismo e instalações especiais.</li>
<li>Orçamento de viabilidade. Para executivo, é preciso medição elemento por
elemento — o que exige o modelo 3D ou takeoff manual das pranchas.</li>
</ul></div>
<div class="aviso" style="border-left-color:#c0392b;background:#fdf0ee;color:#7a1f14">
<b>Uso restrito:</b> estimativa preliminar para decisão de viabilidade. Não substitui
orçamento executivo, composição própria, projeto estrutural nem a responsabilidade
técnica do engenheiro habilitado.</div>
</body></html>"""


if __name__ == "__main__":
    o = levantar()
    (AQUI / "projeto3.json").write_text(json.dumps(o, ensure_ascii=False, indent=2),
                                        encoding="utf-8")
    (AQUI / "projeto3.html").write_text(html(o), encoding="utf-8")
    print(f"área construída: {o['area_construida']} m²  |  varandas: {o['area_varanda']} m²")
    print(f"núcleo SINAPI:   R$ {o['custo_nucleo']:,.2f}")
    print(f"CUB base:        R$ {o['cub_total']:,.2f}   com BDI: R$ {o['cub_com_bdi']:,.2f}")
    print("html gerado: projeto3.html")
