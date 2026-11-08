"""
casa.py — Gera a casa de teste em IFC com geometria e posição corretas,
e exporta os triângulos para o visualizador 3D.

Lição que custou três tentativas: as funções de geometria do ifcopenshell
(add_wall_representation, add_slab_representation) trabalham SEMPRE em metros.
Se o arquivo estiver declarado em milímetros e a posição for gravada em mm,
as peças se separam. Aqui o arquivo é métrico e tudo é metro.

Casa: 10 × 8 m, pé-direito 2,80 m, paredes de 14 cm, laje de 12 cm,
pilar de 20 × 30 cm no centro.
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import ifcopenshell
import ifcopenshell.api
import ifcopenshell.geom

AQUI = Path(__file__).parent
IFC = AQUI / "casa_completa.ifc"

L, P, H = 10.0, 8.0, 2.8
E_PAREDE, E_LAJE = 0.14, 0.12
PILAR_X, PILAR_Y = 0.30, 0.20

f = ifcopenshell.api.run("project.create_file", version="IFC4")
proj = ifcopenshell.api.run("root.create_entity", f, ifc_class="IfcProject",
                            name="Casa Teste 80 m²")
ifcopenshell.api.run("unit.assign_unit", f,
                     length={"is_metric": True, "raw": "METERS"})
mod = ifcopenshell.api.run("context.add_context", f, context_type="Model")
corpo = ifcopenshell.api.run("context.add_context", f, context_type="Model",
                             context_identifier="Body", target_view="MODEL_VIEW",
                             parent=mod)

site = ifcopenshell.api.run("root.create_entity", f, ifc_class="IfcSite", name="Terreno")
bld = ifcopenshell.api.run("root.create_entity", f, ifc_class="IfcBuilding", name="Casa")
andar = ifcopenshell.api.run("root.create_entity", f, ifc_class="IfcBuildingStorey",
                             name="Térreo")
for pai, filho in ((proj, site), (site, bld), (bld, andar)):
    ifcopenshell.api.run("aggregate.assign_object", f, relating_object=pai,
                         products=[filho])


def posicionar(el, x=0.0, y=0.0, z=0.0, ang=0.0):
    loc = f.create_entity("IfcCartesianPoint", Coordinates=(float(x), float(y), float(z)))
    eixo_z = f.create_entity("IfcDirection", DirectionRatios=(0.0, 0.0, 1.0))
    eixo_x = f.create_entity("IfcDirection",
                             DirectionRatios=(float(np.cos(ang)), float(np.sin(ang)), 0.0))
    eix = f.create_entity("IfcAxis2Placement3D", Location=loc, Axis=eixo_z,
                          RefDirection=eixo_x)
    el.ObjectPlacement = f.create_entity("IfcLocalPlacement", RelativePlacement=eix)


def adicionar(classe, nome, rep, x=0.0, y=0.0, z=0.0, ang=0.0,
              qto_nome=None, qto=None):
    el = ifcopenshell.api.run("root.create_entity", f, ifc_class=classe, name=nome)
    ifcopenshell.api.run("geometry.assign_representation", f, product=el,
                         representation=rep)
    posicionar(el, x, y, z, ang)
    ifcopenshell.api.run("spatial.assign_container", f, products=[el],
                         relating_structure=andar)
    if qto_nome:
        q = ifcopenshell.api.run("pset.add_qto", f, product=el, name=qto_nome)
        ifcopenshell.api.run("pset.edit_qto", f, qto=q, properties=qto or {})
    return el


def parede(nome, comprimento, x, y, ang):
    rep = ifcopenshell.api.run("geometry.add_wall_representation", f, context=corpo,
                               length=comprimento, height=H, thickness=E_PAREDE)
    return adicionar("IfcWall", nome, rep, x, y, 0.0, ang, "Qto_WallBaseQuantities",
                     {"Length": comprimento, "Height": H, "Width": E_PAREDE,
                      "NetVolume": round(comprimento * H * E_PAREDE, 3),
                      "NetSideArea": comprimento * H})


parede("Parede Frontal",  L, 0.0, 0.0,           0.0)
parede("Parede Fundos",   L, 0.0, P - E_PAREDE,  0.0)
parede("Parede Esquerda", P, 0.0, 0.0,           np.pi / 2)
parede("Parede Direita",  P, L - E_PAREDE, 0.0,  np.pi / 2)

rep_laje = ifcopenshell.api.run(
    "geometry.add_slab_representation", f, context=corpo, depth=E_LAJE,
    polyline=[(0, 0), (L, 0), (L, P), (0, P), (0, 0)])
adicionar("IfcSlab", "Laje Térreo", rep_laje, 0.0, 0.0, -E_LAJE,
          qto_nome="Qto_SlabBaseQuantities",
          qto={"Width": P, "Length": L, "Depth": E_LAJE,
               "NetVolume": round(L * P * E_LAJE, 3), "GrossArea": L * P})

rep_pilar = ifcopenshell.api.run("geometry.add_wall_representation", f, context=corpo,
                                 length=PILAR_X, height=H, thickness=PILAR_Y)
adicionar("IfcColumn", "P1", rep_pilar, L / 2 - PILAR_X / 2, P / 2 - PILAR_Y / 2, 0.0,
          qto_nome="Qto_ColumnBaseQuantities",
          qto={"NetVolume": round(PILAR_X * PILAR_Y * H, 4),
               "OuterSurfaceArea": round(2 * (PILAR_X + PILAR_Y) * H, 3)})

for classe, nome in (("IfcDoor", "Porta Entrada"), ("IfcWindow", "Janela Sala")):
    e = ifcopenshell.api.run("root.create_entity", f, ifc_class=classe, name=nome)
    ifcopenshell.api.run("spatial.assign_container", f, products=[e],
                         relating_structure=andar)

f.write(str(IFC))
print("IFC:", IFC)

cfg = ifcopenshell.geom.settings()
cfg.set("use-world-coords", True)
malha = []
for el in f.by_type("IfcProduct"):
    if not getattr(el, "Representation", None):
        continue
    try:
        shp = ifcopenshell.geom.create_shape(cfg, el)
    except Exception as exc:                       # noqa: BLE001
        print("  sem geometria:", el.is_a(), getattr(el, "Name", ""), str(exc)[:40])
        continue
    v = np.array(shp.geometry.verts, dtype=float).reshape(-1, 3)
    fc = np.array(shp.geometry.faces, dtype=int).reshape(-1, 3)
    malha.append({"tipo": el.is_a(), "nome": el.Name or "",
                  "verts": v.round(3).tolist(), "faces": fc.tolist()})
    print(f"  {el.is_a():<12}{el.Name or '':<18}"
          f"x {v[:,0].min():>6.2f}..{v[:,0].max():<6.2f}"
          f" y {v[:,1].min():>6.2f}..{v[:,1].max():<6.2f}"
          f" z {v[:,2].min():>6.2f}..{v[:,2].max():<6.2f}")

(AQUI / "malha.json").write_text(json.dumps(malha), encoding="utf-8")
print("malha.json salvo")
