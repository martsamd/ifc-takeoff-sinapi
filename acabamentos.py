"""
acabamentos.py — piso, regularização, forro e vidro, medidos do próprio IFC.

O orçamento anterior cobria alvenaria, revestimento de parede, vergas e
estrutura. Numa casa executiva isso é metade: piso, forro e esquadria pesam
tanto quanto a alvenaria e ficavam de fora — não por falta de dado no modelo,
mas por falta de leitura.

Onde o dado estava
------------------
No modelo real (engenhaBIM 2020), piso não vem como `IfcCovering FLOORING`:
vem nas **camadas** das `IfcSlab`:

    ('Eliane Element T-3000 Hex Concreto AC 30x30', 0.02) + ('Concreto', 0.04)

Ler só o volume da laje mistura cerâmica, argamassa, brita e grama num único
número de "concreto" — e no ARQ isso dava 47,4 m³ onde a camada de concreto é
20,0 m³ e o resto é pavimento. Aqui cada camada vira a sua composição.

Forro vem como `IfcCovering CEILING` (17 unidades) e a área é a projeção em
planta. Vidro vem dentro de `IfcCurtainWall`, nos `IfcPlate` filhos; a estrutura
de alumínio dessas cortinas **não existe na tabela SINAPI** como composição
própria e por isso é pendência declarada, não preço inventado.

Preço depende de área, não de qualidade
---------------------------------------
As três composições de porcelanato 60x60 da tabela não são AC-I/II/III: são
ambiente **< 5 m²**, **5–10 m²** e **> 10 m²**. Escolher sempre a do meio erra o
preço em 24% num banheiro e em 11% numa sala. Aqui a escolha é por área.

Uso
    python acabamentos.py engenhaBIM-ARQ-001.ifc --uf SP --bdi 25
"""
from __future__ import annotations

import sys
from decimal import Decimal

import re

import ifcopenshell
import ifcopenshell.geom
import numpy as np

from precos import preco

# ---------------------------------------------------------------- tabela
# placa -> (código para ambiente <5 m2, 5-10 m2, >10 m2)
PISO = {
    ("porcelanato", "80x80"): ("104596", "104597", "104598"),
    ("porcelanato", "60x60"): ("87261", "87262", "87263"),
    ("esmaltada", "60x60"): ("87255", "87256", "87257"),
    ("esmaltada", "45x45"): ("87249", "87250", "87251"),
    ("esmaltada", "35x35"): ("87246", "87247", "87248"),
}
FORRO_GESSO = "96109"          # m2, ambientes residenciais
REGULARIZACAO = "87298"        # m3, argamassa 1:3 para contrapiso
VIDRO_TEMPERADO_10 = "102181"  # m2, encaixado em perfil U

TAMANHOS = ("30x30", "35x35", "45x45", "60x60", "80x80")

# camadas que não são acabamento de piso: estrutura, base ou área externa
IGNORAR_ACABAMENTO = ("concreto", "argamassa", "brita", "grama", "solo",
                      "regulariza", "contrapiso", "pingadeira", "soleira",
                      "impermeab", "laje", "enchimento")


def _cfg():
    c = ifcopenshell.geom.settings()
    c.set("use-world-coords", True)
    return c


def _malha(el):
    # o Shape tem de continuar vivo: create_shape(...).geometry num temporario
    # e coletado antes da leitura e devolve buffer vazio.
    shp = ifcopenshell.geom.create_shape(_cfg(), el)
    g = shp.geometry
    return np.array(g.verts, dtype=float).reshape(-1, 3)


def area_planta(el) -> float:
    """Área horizontal (projeção em XY), somando só as faces de topo.

    Somar todos os triângulos projetados devolve ZERO num sólido fechado: a
    face de cima projeta +A e a de baixo -A, e o resultado se anula. Some-se
    todos com sinal absoluto e o sólido fechado devolve 2A, não A. Por isso a
    conta é feita por orientação: a soma das faces voltadas para cima (ou para
    baixo, o que for maior) é a área da superfície horizontal, e as faces
    verticais não entram.
    """
    shp = ifcopenshell.geom.create_shape(_cfg(), el)
    g = shp.geometry
    v = np.array(g.verts, dtype=float).reshape(-1, 3)
    f = np.array(g.faces, dtype=int).reshape(-1, 3)
    a, b, c = v[f[:, 0]], v[f[:, 1]], v[f[:, 2]]
    cruz = np.cross(b - a, c - a)
    dobro = np.linalg.norm(cruz, axis=1)          # 2 x area do triangulo
    if not (dobro > 1e-12).any():
        return 0.0
    nz = cruz[:, 2] / dobro
    meio = dobro / 2.0
    cima = float(meio[nz > 0.7].sum())
    baixo = float(meio[nz < -0.7].sum())
    return max(cima, baixo)


def area_painel(el) -> float:
    """Área de um painel vertical: produto das duas maiores dimensões."""
    v = _malha(el)
    if v.size == 0:                   # painel sem geometria: 0, nao excecao
        return 0.0
    d = sorted(np.ptp(v, axis=0), reverse=True)
    return float(d[0] * d[1])


def camadas(el) -> list[tuple[str, float]]:
    for rel in getattr(el, "HasAssociations", []) or []:
        x = getattr(rel, "RelatingMaterial", None)
        if x is None:
            continue
        if x.is_a("IfcMaterialLayerSetUsage"):
            x = x.ForLayerSet
        if x.is_a("IfcMaterialLayerSet"):
            return [(c.Material.Name if c.Material else "?", float(c.LayerThickness))
                    for c in x.MaterialLayers]
    return []


def _tamanho(nome: str) -> str | None:
    # comparação em minúsculas: TAMANHOS é minúsculo e o nome do produto vem
    # em maiúsculas no IFC — comparar sem baixar a caixa devolvia None para
    # todos e a escolha por dimensão nunca acontecia.
    t = nome.lower().replace(" ", "")
    for tam in TAMANHOS:
        if tam in t:
            return tam
    return None


def _classe_piso(nome: str, vira: dict | None = None) -> tuple[str, str] | None:
    vira = vira if vira is not None else {}
    n = nome.lower()
    tam = _tamanho(nome) or "60x60"
    if "porcelanato" in n:
        chave = ("porcelanato", tam)
    elif any(k in n for k in ("cerâm", "ceram", "esmaltada", "eliane", "durafloor",
                              "tívoli", "tivoli", "materia", "matéria")):
        chave = ("esmaltada", "35x35" if tam == "30x30" else tam)
        # "PO" é a sigla de porcelanato na nomenclatura Eliane. Sem a palavra
        # escrita por extenso o motor não tem como afirmar, e a diferença entre
        # cerâmica e porcelanato é de quase o dobro no preço — então precifica
        # o mais barato e AVISA, em vez de escolher o caro por conta própria.
        if " PO " in " " + nome.upper() + " ":
            vira["ressalva_po"].add(nome[:44])
    else:
        return None
    return chave


def _faixa(area: float) -> int:
    if area < 5:
        return 0
    if area <= 10:
        return 1
    return 2


# ---------------------------------------------------------------- medição
def medir(caminho: str) -> dict:
    m = ifcopenshell.open(caminho)
    pisos: dict[tuple, dict] = {}
    regulariz: list[dict] = []
    forros: list[dict] = []
    vidros: list[dict] = []
    pendencias: list[str] = []
    vira = {"ressalva_po": set()}

    for s in m.by_type("IfcSlab"):
        if getattr(s, "PredefinedType", None) == "ROOF":
            continue
        ls = camadas(s)
        if not ls:
            continue
        area = area_planta(s)
        if area <= 0.2:
            continue
        # a camada de acabamento é a PRIMEIRA do conjunto (face superior).
        # Olhar só a última lia "Concreto" e o piso saía 0,0 m2 num projeto
        # com 31 lajes de cerâmica.
        classe = None
        acabamento = ""
        for nome, _ in ls:
            c = _classe_piso(nome, vira)
            if c:
                classe, acabamento = c, nome
                break
        if classe:
            k = (classe, _faixa(area))
            d = pisos.setdefault(k, {"area": 0.0, "n": 0})
            d["area"] += area
            d["n"] += 1
        else:
            topo = ls[0][0]
            if not any(x in topo.lower() for x in IGNORAR_ACABAMENTO):
                pendencias.append(
                    f"laje com acabamento '{topo[:44]}' sem composicao mapeada")
        for nome, esp in ls:
            if "regulariza" in nome.lower() or "contrapiso" in nome.lower():
                regulariz.append({"area": area, "esp": esp, "nome": nome})

    for c in m.by_type("IfcCovering"):
        if (c.PredefinedType or "") != "CEILING":
            continue
        a = area_planta(c)
        if a > 0.2:
            forros.append({"area": a, "nome": c.Name or ""})

    for cw in m.by_type("IfcCurtainWall"):
        placas = [o for r in (getattr(cw, "IsDecomposedBy", []) or [])
                  for o in r.RelatedObjects if o.is_a("IfcPlate")]
        if not placas:
            pendencias.append(
                f"cortina '{cw.Name or ''}' sem painel de vidro (brise/painel): "
                f"estrutura sem composicao na tabela")
            continue
        for pl in placas:
            vidros.append({"area": area_painel(pl), "nome": cw.Name or ""})

    for nome in sorted(vira["ressalva_po"]):
        pendencias.append(
            f"confira o piso '{nome}': 'PO' sugere porcelanato e foi "
            f"precificado como ceramica esmaltada (quase metade do preco)")

    return {"pisos": pisos, "regularizacao": regulariz, "forros": forros,
            "vidros": vidros, "pendentes": sorted(set(pendencias))}


# ---------------------------------------------------------------- orçamento
def orcar(caminho: str, uf: str = "SP", bdi_pct: Decimal = Decimal("25")) -> dict:
    d = medir(caminho)
    itens, pendentes = [], list(d["pendentes"])

    def linha(etapa: str, cod: str, desc: str, qtd: float, un: str) -> None:
        if qtd <= 0:
            return
        p = preco(cod, uf)
        if not p:
            pendentes.append(f"{desc} (cod. {cod} sem preco em {uf})")
            return
        itens.append({"etapa": etapa, "descricao": desc, "codigo": cod,
                      "unidade": p["unidade"] or un, "quantidade": round(qtd, 2),
                      "preco": p["preco"], "total": round(qtd * p["preco"], 2)})

    rotulo = {"porcelanato": "porcelanato", "esmaltada": "ceramica esmaltada"}
    for (classe, faixa), v in sorted(d["pisos"].items()):
        # placa que não existe na tabela (100x100, 30x30) cai na dimensão mais
        # próxima da mesma classe — e isso vai escrito, não escondido.
        if (classe[0], classe[1]) not in PISO:
            base = classe[0]
            usada = "80x80" if base == "porcelanato" and classe[1] >= "80x80" else "60x60"
            if (base, usada) not in PISO:
                usada = "60x60"
            pendentes.append(
                f"piso {base} {classe[1]} precificado como {usada} "
                f"(placa fora da tabela SINAPI)")
            classe = (base, usada)
        cod = PISO[(classe[0], classe[1])][faixa]
        faixa_txt = ("<5", "5-10", ">10")[faixa]
        linha("Piso", cod,
              f"piso {rotulo.get(classe[0], classe[0])} {classe[1]} "
              f"(ambiente {faixa_txt} m2)", v["area"], "m2")

    vol_reg = sum(r["area"] * r["esp"] for r in d["regularizacao"])
    if vol_reg > 0:
        linha("Regularizacao", REGULARIZACAO,
              "argamassa de regularizacao para piso", vol_reg, "m3")

    area_forro = sum(f["area"] for f in d["forros"])
    if area_forro > 0:
        linha("Forro", FORRO_GESSO, "forro em placas de gesso", area_forro, "m2")

    area_vidro = sum(v["area"] for v in d["vidros"])
    if area_vidro > 0:
        linha("Esquadria", VIDRO_TEMPERADO_10,
              "vidro temperado 10 mm em perfil U", area_vidro, "m2")

    pendentes = list(dict.fromkeys(pendentes))   # sem repetir a mesma ressalva
    direto = sum(i["total"] for i in itens)
    bdi = Decimal(1) + bdi_pct / Decimal(100)
    return {"itens": itens, "pendentes": pendentes,
            "areas": {"piso": sum(v["area"] for v in d["pisos"].values()),
                      "regularizacao_m3": round(vol_reg, 2),
                      "forro": round(area_forro, 2),
                      "vidro": round(area_vidro, 2),
                      "forros_n": len(d["forros"]),
                      "placas_n": len(d["vidros"])},
            "total_direto": round(direto, 2),
            "total": round(float(Decimal(str(direto)) * bdi), 2),
            "uf": uf, "bdi_pct": float(bdi_pct)}


def relatorio(r: dict) -> str:
    a = r["areas"]
    L = [f"ACABAMENTOS — {r['uf']} · BDI {r['bdi_pct']:.0f}%",
         f"  piso {a['piso']:.1f} m2 · regularizacao {a['regularizacao_m3']:.2f} m3 · "
         f"forro {a['forro']:.1f} m2 ({a['forros_n']} pecas) · "
         f"vidro {a['vidro']:.1f} m2 ({a['placas_n']} placas)", ""]
    for i in r["itens"]:
        L.append(f"  {i['codigo']:<7} {i['quantidade']:>9.2f} {i['unidade']:<3} "
                 f"R$ {i['preco']:>9.2f} = R$ {i['total']:>11,.2f}  {i['descricao'][:46]}")
    L.append("")
    L.append(f"  DIRETO R$ {r['total_direto']:,.2f}   |   COM BDI R$ {r['total']:,.2f}")
    if r["pendentes"]:
        L.append("  PENDENCIAS:")
        for p in r["pendentes"]:
            L.append(f"    - {p}")
    return "\n".join(L)


if __name__ == "__main__":
    arq = sys.argv[1]
    uf = "SP"
    bdi = Decimal("25")
    if "--uf" in sys.argv:
        uf = sys.argv[sys.argv.index("--uf") + 1]
    if "--bdi" in sys.argv:
        bdi = Decimal(sys.argv[sys.argv.index("--bdi") + 1])
    print(relatorio(orcar(arq, uf, bdi)))
