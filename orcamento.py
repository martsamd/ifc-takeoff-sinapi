"""
orcamento.py — Transforma o IFC em orçamento, com preço SINAPI de São Paulo.

Fluxo: extrator.py (IFC -> quantidades)  ->  composicoes.csv (tipo -> composição)
       -> este módulo (quantidade x preço + BDI)  ->  HTML e PDF.

Duas honestidades embutidas no desenho:

1. O que não tem quantidade no IFC não é inventado: aparece como PENDENTE na
   lista, para ninguém fechar orçamento sobre dado inventado.
2. O aço é estimado por taxa (kg/m³), porque o IFC normalmente não traz armadura.
   A taxa é premissa de projeto, não medição do modelo. Se o modelo tiver
   IfcReinforcingBar, o correto é somar o peso real — ficou como próximo passo.

Preços: SINAPI SP, referência 06/2026, tabela ISD (sem desoneração).
Uso:
    python orcamento.py casa_teste.ifc --bdi 25
"""
from __future__ import annotations

import csv
import json
import sys
from decimal import Decimal
from pathlib import Path

from extrator import extrair

AQUI = Path(__file__).parent
TAXAS_ACO = {"aco_80kg_m3": Decimal("80"), "aco_100kg_m3": Decimal("100"),
             "aco_120kg_m3": Decimal("120")}
PESO_ACO_KG_M3 = Decimal("100")      # padrão quando a regra não especifica


def carregar_composicoes() -> dict[str, list[dict]]:
    tabela: dict[str, list[dict]] = {}
    with open(AQUI / "composicoes.csv", encoding="utf-8") as fh:
        for linha in csv.DictReader(fh):
            tabela.setdefault(linha["tipo_ifc"], []).append(linha)
    return tabela


def _quantidade(item: dict, base: str) -> Decimal | None:
    """Quanto de cada composição o elemento consome, conforme a base da regra."""
    if base == "volume":
        return Decimal(str(item["quantidade"]))
    if base == "area_lateral":
        for s in item.get("secundarias", []):
            if s["unidade"] == "m2":
                return Decimal(str(s["quantidade"]))
        return None                      # sem área declarada: não inventa
    if base == "unidade":
        return Decimal("1")
    if base in TAXAS_ACO:
        return Decimal(str(item["quantidade"])) * TAXAS_ACO[base]
    return None


def orcar(ifc: str, bdi_pct: Decimal = Decimal("25")) -> dict:
    dados = extrair(ifc)
    comps = carregar_composicoes()
    linhas: list[dict] = []
    pendentes: list[str] = []

    for item in dados["itens"]:
        regras = comps.get(item["tipo"])
        if not regras:
            continue
        for r in regras:
            qtd = _quantidade(item, r["base"])
            preco = Decimal(r["preco"])
            if qtd is None or preco == 0:
                pendentes.append(f"{item['tipo']} {item['nome'] or item['global_id'][:8]}"
                                 f" — {r['descricao'][:60]} (falta {r['base']})")
                continue
            linhas.append({
                "item": item["tipo"].replace("Ifc", ""),
                "nome": item["nome"],
                "codigo": r["composicao"],
                "descricao": r["descricao"],
                "unidade": r["unidade"],
                "quantidade": float(qtd),
                "preco": float(preco),
                "total": float(qtd * preco),
            })

    # consolida linhas iguais (mesma composição) somando quantidade
    consolidado: dict[str, dict] = {}
    for l in linhas:
        chave = l["codigo"] + l["descricao"]
        if chave in consolidado:
            consolidado[chave]["quantidade"] += l["quantidade"]
            consolidado[chave]["total"] += l["total"]
        else:
            consolidado[chave] = dict(l)

    itens = sorted(consolidado.values(), key=lambda x: -x["total"])
    total_direto = sum(Decimal(str(l["total"])) for l in itens)
    bdi = total_direto * bdi_pct / 100
    return {
        "obra": dados["obra"],
        "arquivo": dados["arquivo"],
        "referencia": "SINAPI SP 06/2026 (ISD)",
        "itens": itens,
        "pendentes": sorted(set(pendentes)),
        "total_direto": float(total_direto),
        "bdi_pct": float(bdi_pct),
        "bdi": float(bdi),
        "total": float(total_direto + bdi),
    }


def br(v: float, casas: int = 2) -> str:
    """Número no formato brasileiro: 1.234,56"""
    return f"{v:,.{casas}f}".replace(",", "X").replace(".", ",").replace("X", ".")


def html(o: dict) -> str:
    linhas = "\n".join(
        f"<tr><td>{l['item']}</td><td class='d'>{l['descricao']}</td>"
        f"<td class='c'>{l['codigo']}</td><td class='c'>{l['unidade']}</td>"
        f"<td class='n'>{br(l['quantidade'])}</td><td class='n'>R$ {br(l['preco'])}</td>"
        f"<td class='n'>R$ {br(l['total'])}</td></tr>"
        for l in o["itens"])
    pend = "".join(f"<li>{p}</li>" for p in o["pendentes"]) or "<li>nenhuma</li>"
    return f"""<!doctype html><html><head><meta charset="utf-8"><style>
@page {{ size: A4; margin: 18mm 14mm; }}
body {{ font-family: "Segoe UI", Arial, sans-serif; font-size: 10px; color: #1a1a1a; }}
h1 {{ font-size: 17px; margin: 0 0 2px; }}
.sub {{ color: #666; font-size: 10px; margin-bottom: 14px; }}
table {{ width: 100%; border-collapse: collapse; margin-top: 6px; }}
th {{ background: #1f3b57; color: #fff; font-size: 9px; text-align: left; padding: 6px 5px; }}
td {{ padding: 5px; border-bottom: 1px solid #e2e2e2; vertical-align: top; }}
td.d {{ font-size: 8.5px; }}
td.c {{ text-align: center; font-size: 8.5px; }}
td.n {{ text-align: right; white-space: nowrap; }}
tr:nth-child(even) td {{ background: #f7f9fb; }}
.tot {{ margin-top: 12px; width: 60%; margin-left: 40%; }}
.tot td {{ border: none; padding: 4px 5px; }}
.tot .lbl {{ text-align: right; color: #444; }}
.tot .val {{ text-align: right; font-weight: 600; }}
.grande {{ font-size: 13px; border-top: 2px solid #1f3b57; }}
.aviso {{ margin-top: 16px; font-size: 8.5px; color: #7a4a00; background: #fff8e8;
           border-left: 3px solid #e0a800; padding: 8px 10px; }}
.aviso ul {{ margin: 4px 0 0 14px; padding: 0; }}
</style></head><body>
<h1>Orçamento preliminar — {o['obra']}</h1>
<div class="sub">Arquivo: {o['arquivo']} &nbsp;|&nbsp; Preços: {o['referencia']}
&nbsp;|&nbsp; BDI: {o['bdi_pct']:.0f}%</div>
<table><thead><tr><th>Elemento</th><th>Composição SINAPI</th><th>Código</th><th>Un</th>
<th style="text-align:right">Qtd</th><th style="text-align:right">Preço unit.</th>
<th style="text-align:right">Total</th></tr></thead><tbody>
{linhas}
</tbody></table>
<table class="tot">
<tr><td class="lbl">Custo direto</td><td class="val">R$ {br(o['total_direto'])}</td></tr>
<tr><td class="lbl">BDI {o['bdi_pct']:.0f}%</td><td class="val">R$ {br(o['bdi'])}</td></tr>
<tr class="grande"><td class="lbl"><b>Total</b></td><td class="val">R$ {br(o['total'])}</td></tr>
</table>
<div class="aviso"><b>Pendências — não incluídas no total:</b><ul>{pend}</ul></div>
<div class="aviso" style="border-left-color:#c0392b;background:#fdf0ee;color:#7a1f14">
Orçamento preliminar gerado a partir do modelo. Não substitui projeto executivo,
composição própria nem a conferência do engenheiro responsável. Aço estimado por
taxa kg/m³; formas e esquadrias dependem de medição específica.</div>
</body></html>"""


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("uso: python orcamento.py modelo.ifc [--bdi 25]")
        raise SystemExit(1)
    bdi = Decimal("25")
    if "--bdi" in sys.argv:
        bdi = Decimal(sys.argv[sys.argv.index("--bdi") + 1])
    o = orcar(sys.argv[1], bdi)

    print(f"obra: {o['obra']}  |  {o['referencia']}  |  BDI {o['bdi_pct']:.0f}%\n")
    print(f"{'elemento':<10}{'código':<8}{'un':<4}{'qtd':>10}{'preço':>11}{'total':>13}  composição")
    print("-" * 108)
    for l in o["itens"]:
        print(f"{l['item']:<10}{l['codigo']:<8}{l['unidade']:<4}{l['quantidade']:>10.2f}"
              f"{l['preco']:>11.2f}{l['total']:>13.2f}  {l['descricao'][:44]}")
    print("-" * 108)
    print(f"{'custo direto':<22}{o['total_direto']:>72.2f}")
    print(f"{'BDI':<22}{o['bdi']:>72.2f}")
    print(f"{'TOTAL':<22}{o['total']:>72.2f}")
    if o["pendentes"]:
        print("\npendências (fora do total):")
        for p in o["pendentes"]:
            print("  -", p)

    saida = AQUI / "orcamento.html"
    saida.write_text(html(o), encoding="utf-8")
    (AQUI / "orcamento.json").write_text(json.dumps(o, ensure_ascii=False, indent=2),
                                         encoding="utf-8")
    print(f"\nhtml: {saida}")
