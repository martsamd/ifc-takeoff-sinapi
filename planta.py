"""
planta.py — Gera planta baixa (corte horizontal) a partir de um IFC.

Como funciona: pega a geometria de cada elemento, corta na altura de interesse
(1,20 m, altura usual de corte para planta baixa), projeta no plano XY e desenha
o contorno. Parede virada em planta vira polígono; pilar vira retângulo fechado.

Saída: SVG em escala, com cota geral e carimbo simples. SVG porque não depende
de biblioteca nenhuma e imprime vetorial, sem perder qualidade.

Uso:
    python planta.py casa_completa.ifc --corte 1.2
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import ifcopenshell
import ifcopenshell.geom

AQUI = Path(__file__).parent
CORTE = 1.2                    # altura do corte (m)
CORES = {"IfcWall": "#2f3b46", "IfcColumn": "#b5561f", "IfcSlab": "#c9cfd4",
         "IfcBeam": "#7a8794", "IfcDoor": "#8fa8bd", "IfcWindow": "#8fa8bd"}


def hull(pontos: np.ndarray) -> list[tuple[float, float]]:
    """Fecho convexo (monotone chain) — sem dependência externa."""
    pts = sorted({(round(float(x), 4), round(float(y), 4)) for x, y in pontos})
    if len(pts) < 3:
        return pts

    def cruz(o, a, b):
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])

    baixo: list = []
    for p in pts:
        while len(baixo) >= 2 and cruz(baixo[-2], baixo[-1], p) <= 0:
            baixo.pop()
        baixo.append(p)
    cima: list = []
    for p in reversed(pts):
        while len(cima) >= 2 and cruz(cima[-2], cima[-1], p) <= 0:
            cima.pop()
        cima.append(p)
    return baixo[:-1] + cima[:-1]


def cortar(caminho: str, altura: float = CORTE) -> dict:
    modelo = ifcopenshell.open(caminho)
    cfg = ifcopenshell.geom.settings()
    cfg.set("use-world-coords", True)
    formas = []

    for el in modelo.by_type("IfcProduct"):
        if el.is_a() in ("IfcSlab", "IfcRoof", "IfcSite", "IfcBuildingStorey"):
            continue
        if not getattr(el, "Representation", None):
            continue
        try:
            shp = ifcopenshell.geom.create_shape(cfg, el)
        except Exception:                            # noqa: BLE001
            continue
        v = np.array(shp.geometry.verts, dtype=float).reshape(-1, 3)
        f = np.array(shp.geometry.faces, dtype=int).reshape(-1, 3)
        if not len(f):
            continue
        # triângulos que atravessam o plano de corte
        pts = []
        for tri in f:
            zs = v[tri, 2]
            if zs.min() <= altura <= zs.max():
                pts.extend(v[tri][:, :2])
        if pts:
            contorno = hull(np.array(pts))
            if len(contorno) >= 3:
                formas.append({"tipo": el.is_a(), "nome": el.Name or "",
                               "pts": contorno})
    return {"formas": formas, "modelo": modelo}


def svg(dados: dict, altura: float = CORTE) -> str:
    formas = dados["formas"]
    if not formas:
        return "<svg xmlns='http://www.w3.org/2000/svg' width='400' height='200'></svg>"
    todos = np.array([p for f in formas for p in f["pts"]])
    x0, y0 = todos.min(axis=0)
    x1, y1 = todos.max(axis=0)
    larg, prof = x1 - x0, y1 - y0

    esc = 100.0                                     # 1 m = 100 px
    m = 70                                          # margem
    W = larg * esc + 2 * m
    H = prof * esc + 2 * m + 60

    def X(x): return m + (x - x0) * esc
    def Y(y): return m + (y1 - y) * esc             # y cresce para cima

    partes = []
    for f in formas:
        pts = " ".join(f"{X(x):.1f},{Y(y):.1f}" for x, y in f["pts"])
        cor = CORES.get(f["tipo"], "#888")
        partes.append(f"<polygon points='{pts}' fill='{cor}' stroke='#1b232a' "
                      f"stroke-width='1.1' opacity='0.92'/>")

    # cotas gerais (largura e profundidade)
    cotas = [
        f"<line x1='{X(x0)}' y1='{Y(y0)+28}' x2='{X(x1)}' y2='{Y(y0)+28}' "
        f"stroke='#333' stroke-width='0.8' marker-start='url(#s)' marker-end='url(#s)'/>",
        f"<text x='{(X(x0)+X(x1))/2}' y='{Y(y0)+44}' font-size='12' text-anchor='middle' "
        f"fill='#333'>{larg:.2f} m</text>",
        f"<line x1='{X(x0)-28}' y1='{Y(y0)}' x2='{X(x0)-28}' y2='{Y(y1)}' "
        f"stroke='#333' stroke-width='0.8' marker-start='url(#s)' marker-end='url(#s)'/>",
        f"<text x='{X(x0)-36}' y='{(Y(y0)+Y(y1))/2:.0f}' font-size='12' text-anchor='middle' "
        f"fill='#333' transform='rotate(-90 {X(x0)-36} {(Y(y0)+Y(y1))/2:.0f})'>"
        f"{prof:.2f} m</text>",
    ]

    # escala gráfica de 1 m
    esc_y = H - 26
    escala = (f"<line x1='{m}' y1='{esc_y}' x2='{m+esc}' y2='{esc_y}' stroke='#333' "
              f"stroke-width='3'/><line x1='{m}' y1='{esc_y-5}' x2='{m}' y2='{esc_y+5}' "
              f"stroke='#333'/><line x1='{m+esc}' y1='{esc_y-5}' x2='{m+esc}' "
              f"y2='{esc_y+5}' stroke='#333'/>"
              f"<text x='{m+esc+8}' y='{esc_y+4}' font-size='11' fill='#333'>1 m</text>")

    legenda = ""
    tipos = sorted({f["tipo"].replace("Ifc", "") for f in formas})
    for i, t in enumerate(tipos):
        cor = CORES.get("Ifc" + t, "#888")
        x = W - 150
        legenda += (f"<rect x='{x}' y='{20+i*18}' width='11' height='11' fill='{cor}'/>"
                    f"<text x='{x+17}' y='{29+i*18}' font-size='11' fill='#333'>{t}</text>")

    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="{W:.0f}" height="{H:.0f}"
viewBox="0 0 {W:.0f} {H:.0f}">
<defs><marker id="s" markerWidth="6" markerHeight="6" refX="3" refY="3" orient="auto">
<path d="M0,0 L6,3 L0,6 z" fill="#333"/></marker></defs>
<rect width="100%" height="100%" fill="#fbfbfa"/>
<text x="{m}" y="26" font-size="15" font-weight="600" fill="#1b232a">PLANTA BAIXA — corte a {altura:.2f} m</text>
<text x="{m}" y="44" font-size="11" fill="#666">{len(formas)} elementos no corte ·
escala gráfica abaixo · medidas em metros</text>
{''.join(legenda)}
{''.join(partes)}
{''.join(cotas)}
{escala}
</svg>"""


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("uso: python planta.py modelo.ifc [--corte 1.2]")
        raise SystemExit(1)
    h = CORTE
    if "--corte" in sys.argv:
        h = float(sys.argv[sys.argv.index("--corte") + 1])
    dados = cortar(sys.argv[1], h)
    saida = AQUI / "planta.svg"
    saida.write_text(svg(dados, h), encoding="utf-8")
    print(f"formas no corte: {len(dados['formas'])}")
    for f in dados["formas"]:
        print(f"  {f['tipo']:<12}{f['nome']}")
    print("svg:", saida)
