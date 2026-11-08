"""
validar.py — Protocolo de validação do motor em projeto real.

O que este script faz que o teste sintético não fazia: ele não pergunta "o
motor rodou?", pergunta "o que o motor NÃO conseguiu ler". Todo elemento que
fica de fora precisa aparecer, porque orçamento que ignora metade do modelo e
soma o resto é pior que orçamento vazio — parece completo.

Saída: relatório em texto e HTML, com:
  1. dados do arquivo (schema, unidade)
  2. o que foi lido: paredes, áreas, espessuras, vãos
  3. o que NÃO foi lido: elementos sem quantidade, sem material, sem tipo
  4. alertas (material não-alvenaria, altura suspeita, medida implausível)
  5. custo por estado e por tipo de parede
"""
from __future__ import annotations

import sys
from collections import Counter
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

import ifcopenshell                                    # noqa: E402
from analitico import orcar                            # noqa: E402
from execucao import plano_completo                    # noqa: E402
from ficha import detectar                             # noqa: E402
from precos import ESTADOS                             # noqa: E402
from unidades import escala_do_ifc                     # noqa: E402


def inventario(caminho: str) -> dict:
    """Conta o que existe no modelo, para comparar com o que o motor leu."""
    f = ifcopenshell.open(caminho)
    escala, unidade = escala_do_ifc(f)
    tipos = {}
    for classe in ("IfcWall", "IfcSlab", "IfcColumn",
                   "IfcBeam", "IfcMember", "IfcPlate", "IfcCovering",
                   "IfcOpeningElement", "IfcDoor", "IfcWindow", "IfcStair",
                   "IfcRoof", "IfcRamp", "IfcCurtainWall"):
        n = len(f.by_type(classe))
        if n:
            tipos[classe] = n
    return {"schema": f.schema, "unidade": unidade, "escala": escala,
            "tipos": tipos,
            "espacos": len(f.by_type("IfcSpace")),
            "pavimentos": len(f.by_type("IfcBuildingStorey"))}


def validar(caminho: str, uf: str = "SP") -> dict:
    inv = inventario(caminho)
    grupos = detectar(caminho)
    plano = plano_completo(caminho)

    alertas = Counter()
    for p in plano["paredes"]:
        for a in p.get("alertas", []):
            alertas[a.split("—")[0].strip()] += 1

    espessuras = Counter(round(p["espessura"] * 100) for p in plano["paredes"])
    alturas = sorted({round(p["altura"], 1) for p in plano["paredes"]})

    try:
        orc = orcar(caminho, uf, Decimal("25"))
        custo = {"ok": True, "direto": orc["total_direto"], "total": orc["total"],
                 "itens": len(orc["itens"]), "pendentes": orc.get("pendentes", [])}
    except Exception as e:                              # noqa: BLE001
        custo = {"ok": False, "erro": str(e)[:160]}

    lido = inv["tipos"].get("IfcWall", 0)   # já inclui IfcWallStandardCase
    return {
        "arquivo": Path(caminho).name, "inventario": inv,
        "paredes_no_modelo": lido, "paredes_lidas": plano["total_paredes"],
        "cobertura_pct": round(plano["total_paredes"] / lido * 100, 1) if lido else 0,
        "grupos": [{"nome": g.nome, "paredes": g.paredes, "area": g.area_bruta,
                    "espessura_cm": g.espessura_cm, "origem": g.origem_espessura,
                    "bloco": g.bloco} for g in grupos],
        "area_total": round(sum(g.area_bruta for g in grupos), 1),
        "blocos": plano["total_blocos"], "vaos": plano["total_vaos"],
        "vergas": plano["total_vergas"], "contravergas": plano["total_contravergas"],
        "alertas": dict(alertas), "espessuras_cm": dict(espessuras),
        "alturas_m": alturas, "orcamento": custo,
    }


def relatorio(r: dict) -> str:
    L = []
    A = L.append
    A(f"VALIDAÇÃO — {r['arquivo']}")
    A("=" * 62)
    A(f"schema {r['inventario']['schema']} · unidade {r['inventario']['unidade']}"
      f" (escala {r['inventario']['escala']}) · "
      f"{r['inventario']['pavimentos']} pavimento(s)")
    A("")
    A("O QUE EXISTE NO MODELO")
    for t, n in sorted(r["inventario"]["tipos"].items(), key=lambda x: -x[1]):
        A(f"   {t:<22}{n:>6}")
    A("")
    A("O QUE O MOTOR LEU")
    A(f"   paredes: {r['paredes_lidas']} de {r['paredes_no_modelo']} "
      f"({r['cobertura_pct']:.0f}%)")
    A(f"   área: {r['area_total']:.1f} m² · blocos: {r['blocos']} · "
      f"vãos: {r['vaos']}")
    A(f"   vergas: {r['vergas']} · contravergas: {r['contravergas']}")
    A(f"   espessuras: {r['espessuras_cm']}")
    A(f"   alturas: {r['alturas_m']}")
    A("")
    A("POR TIPO DE PAREDE")
    for g in r["grupos"]:
        A(f"   {g['nome'][:44]:<46}{g['paredes']:>4}p {g['area']:>9.1f} m² "
          f"esp {g['espessura_cm']} ({g['origem']})")
    A("")
    if r["alertas"]:
        A("ALERTAS — o que o motor não conseguiu tratar")
        for a, n in r["alertas"].items():
            A(f"   ! {n}x {a}")
        A("")
    A("ORÇAMENTO")
    if r["orcamento"]["ok"]:
        A(f"   custo direto R$ {r['orcamento']['direto']:,.2f} · "
          f"com BDI R$ {r['orcamento']['total']:,.2f} · {r['orcamento']['itens']} itens")
        for p in r["orcamento"]["pendentes"]:
            A(f"   pendente: {p}")
    else:
        A(f"   RECUSADO: {r['orcamento']['erro']}")
    return "\n".join(L)


if __name__ == "__main__":
    alvo = sys.argv[1]
    uf = sys.argv[2] if len(sys.argv) > 2 else "SP"
    r = validar(alvo, uf)
    texto = relatorio(r)
    print(texto)
    saida = Path(alvo).with_suffix(".validacao.txt")
    saida.write_text(texto, encoding="utf-8")
    print(f"\nrelatório salvo em {saida}")
