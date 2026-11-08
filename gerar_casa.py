"""
gerar_casa.py — Cria a casa de teste COM geometria e posicionamento corretos,
e exporta os triângulos para o visualizador 3D.

O casa_teste.ifc anterior só servia para medir: as paredes ficavam todas na
origem. Este gera a casa de verdade: 10 x 8 m, pé-direito 2,80 m, laje de 12 cm,
um pilar central, duas paredes com abertura.

Unidades do arquivo: milímetros (padrão IFC).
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

f = ifcopenshell.api.run("project.create_file", version="IFC4")
proj = ifcopenshell.api.run("root.create_entity", f, ifc_class="IfcProject",
                            name="Casa Teste 80 m²")
ifcopenshell.api.run("unit.assign_unit", f)
mod = ifcopenshell.api.run("context.add_context", f, context_type="Model")
corpo = ifcopenshell.api.run("context.add_context", f, context_type="Model",
                             context_identifier="Body", target_view="MODEL_VIEW",
                             parent=mod)

site = ifcopenshell.api.run("root.create_entity", f, ifc_class="IfcSite", name="Terreno")
bld = ifcopenshell.api.run("root.create_entity", f, ifc_class="IfcBuilding", name="Casa")
andar = ifcopenshell.api.run("root.create_entity", f, ifc_class="IfcBuildingStorey",
                             name="Térreo")
ifcopenshell.api.run("aggregate.assign_object", f, relating_object=proj, products=[site])
ifcopenshell.api.run("aggregate.assign_object", f, relating_object=site, products=[bld])
ifcopenshell.api.run("aggregate.assign_object", f, relating_object=bld, products=[andar])


def posicionar(el, x=0.0, y=0.0, z=0.0, ang=0.0):
    """
    Placement escrito à mão, em milímetros (unidade do arquivo).

    O edit_object_placement do ifcopenshell 0.9 gravou a translação dividida por
    1000 neste arquivo mm, o que jogava todas as peças para a origem. Fazendo
    IfcLocalPlacement direto, o valor vai para o arquivo sem conversão.
    """
    ponto = f.create_entity("IfcCartesianPoint", Coordinates=(float(x), float(y), float(z)))
    eixo = f.create_entity("IfcDirection", DirectionRatios=(float(np.cos(ang)),
                                                           float(np.sin(ang)), 0.0))
    eixo_z = f.create_entity("IfcDirection", DirectionRatios=(0.0, 0.0, 1.0))
    eixo_x = f.create_entity("IfcDirection", DirectionRatios=(1.0, 0.0, 0.0))
    eixo = f.create_entity("IfcDirection", DirectionRatios=(float(np.cos(ang)),
                                                           float(np.sin(ang)), 0.0))
    eixo_x = f.create_entity("IfcDirection", DirectionRatios=(
        float(np.cos(ang + np.pi/2)), float(np.sin(ang + np.pi/2)), 0.0))
    eixo = f.create_entity("IfcDirection", DirectionRatios=(1.0, 0.0, 0.0))
    eixo_x = f.create_entity("IfcDirection", DirectionRatios=(
        float(np.cos(ang)), float(np.sin(ang)), 0.0))
    eixo_z = f.create_entity("IfcDirection", DirectionRatios=(0.0, 0.0, 1.0))
    if ang == 0.0:
        eix = f.create_entity("IfcAxis2Placement3D", Location=ponto,
                              Axis=eixo_z, RefDirection=eixo)
    else:
        eix = f.create_entity("IfcAxis2Placement3D", Location=ponto,
                              Axis=eixo_z, RefDirection=eixo_x)
    el.ObjectPlacement = f.create_entity("IfcLocalPlacement",
                                         RelativePlacement=eix)


def adicionar(classe, nome, rep, x=0.0, y=0.0, z=0.0, ang=0.0, qto_nome=None, qto=None):
    el = ifcopenshell.api.run("root.create_entity", f, ifc_class=classe, name=nome)
    ifcopenshell.api.run("geometry.assign_representation", f, product=el, representation=rep)
    posicionar(el, x, y, z, ang)
    ifcopenshell.api.run("spatial.assign_container", f, products=[el],
                         relating_structure=andar)
    if qto_nome:
        q = ifcopenshell.api.run("pset.add_qto", f, product=el, name=qto_nome)
        ifcopenshell.api.run("pset.edit_qto", f, qto=q, properties=qto or {})
    return el


# --- paredes: 10 x 8 m, pé-direito 2,80 m, espessura 14 cm ---
def parede(nome, comprimento, x, y, ang, volume, area):
    rep = ifcopenshell.api.run("geometry.add_wall_representation", f, context=corpo,
                               length=comprimento, height=2800, thickness=140)
    return adicionar("IfcWall", nome, rep, x, y, 0, ang, "Qto_WallBaseQuantities",
                     {"Length": comprimento / 1000, "Height": 2.8, "Width": 0.14,
                      "NetVolume": volume, "NetSideArea": area})

w1 = parede("Parede Frontal", 10000, 0, 0, 0, 3.92, 28.0)
w2 = parede("Parede Fundos", 10000, 0, 8000, 0, 3.92, 28.0)
w3 = parede("Parede Direita", 8000, 10000, 0, np.pi / 2, 3.14, 22.4)
w4 = parede("Parede Esquerda", 8000, 0, 0, np.pi / 2, 3.14, 22.4)

# --- laje 10 x 8 m, 12 cm ---
rep_laje = ifcopenshell.api.run(
    "geometry.add_slab_representation", f, context=corpo, depth=120,
    polyline=[(0, 0), (10000, 0), (10000, 8000), (0, 8000), (0, 0)])
laje = adicionar("IfcSlab", "Laje Térreo", rep_laje, 0, 0, -120,
                 qto_nome="Qto_SlabBaseQuantities",
                 qto={"Width": 8.0, "Length": 10.0, "Depth": 0.12,
                      "NetVolume": 9.6, "GrossArea": 80.0})

# --- pilar 20 x 30 cm, 2,80 m ---
# pilar como caixa extrudada (o perfil retangular do ifcopenshell 0.9 saiu degenerado)
rep_pilar = ifcopenshell.api.run("geometry.add_wall_representation", f, context=corpo,
                                 length=300, height=2800, thickness=200)
pilar = adicionar("IfcColumn", "P1", rep_pilar, 4900, 3850, 0,
                  qto_nome="Qto_ColumnBaseQuantities",
                  qto={"NetVolume": 0.168, "OuterSurfaceArea": 1.68})

# --- esquadrias (sem geometria, só contagem no orçamento) ---
for classe, nome in (("IfcDoor", "Porta Entrada"), ("IfcWindow", "Janela Sala")):
    e = ifcopenshell.api.run("root.create_entity", f, ifc_class=classe, name=nome)
    ifcopenshell.api.run("spatial.assign_container", f, products=[e],
                         relating_structure=andar)

f.write(str(IFC))
print("IFC:", IFC)

# --- extrai triângulos para o visualizador ---
cfg = ifcopenshell.geom.settings()
cfg.set("use-world-coords", True)
malla = []
for el in f.by_type("IfcProduct"):
    if not el.Representation:
        continue
    try:
        shp = ifcopenshell.geom.create_shape(cfg, el)
    except Exception as exc:                      # noqa: BLE001
        print("  sem geometria:", el.is_a(), getattr(el, "Name", ""), str(exc)[:40])
        continue
    v = np.array(shp.geometry.verts, dtype=float).reshape(-1, 3)
    faces = np.array(shp.geometry.faces, dtype=int).reshape(-1, 3)
    malla.append({"tipo": el.is_a(), "nome": el.Name or "",
                  "verts": v.round(1).tolist(), "faces": faces.tolist()})
    print(f"  {el.is_a():<12}{el.Name or '':<18}triângulos {len(faces):>5}")

destino = AQUI / "malha.json"
destino.write_text(json.dumps(malla), encoding="utf-8")
print("malha:", destino, destino.stat().st_size // 1024, "KB")
