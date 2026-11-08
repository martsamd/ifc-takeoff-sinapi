"""
casa_tipos.py — Casa de teste com o que um export decente do Revit traz:
tipo de parede, camada de material com espessura e abertura de porta.

Serve para provar que o motor lê a espessura do modelo em vez de assumir 14 cm.
Aqui convivem parede externa de 14 cm e interna de 9 cm — se o orçamento tratar
as duas como iguais, o teste falha.
"""
from __future__ import annotations

import ifcopenshell
import ifcopenshell.api
import numpy as np
from pathlib import Path

AQUI = Path(__file__).parent
SAIDA = AQUI / "casa_tipos.ifc"

L, P, H = 10.0, 8.0, 2.8
E_EXT, E_INT, E_LAJE = 0.14, 0.09, 0.12

f = ifcopenshell.api.run("project.create_file", version="IFC4")
proj = ifcopenshell.api.run("root.create_entity", f, ifc_class="IfcProject",
                            name="Casa Tipos — 14 e 9 cm")
ifcopenshell.api.run("unit.assign_unit", f, length={"is_metric": True, "raw": "METERS"})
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


def tipo_parede(nome, espessura_m, material):
    """IfcWallType + camada de material com a espessura real."""
    wt = f.create_entity("IfcWallType", GlobalId=ifcopenshell.guid.new(),
                         Name=nome, PredefinedType="STANDARD")
    mat = f.create_entity("IfcMaterial", Name=material)
    camada = f.create_entity("IfcMaterialLayer", Material=mat,
                             LayerThickness=espessura_m)
    layerset = f.create_entity("IfcMaterialLayerSet", MaterialLayers=[camada],
                               LayerSetName=nome)
    uso = f.create_entity("IfcMaterialLayerSetUsage", ForLayerSet=layerset,
                          LayerSetDirection="AXIS2", DirectionSense="POSITIVE",
                          OffsetFromReferenceLine=0.0)
    return wt, camada, uso


def parede(nome, comprimento, espessura, wt, uso, x, y, ang):
    rep = ifcopenshell.api.run("geometry.add_wall_representation", f, context=corpo,
                               length=comprimento, height=H, thickness=espessura)
    w = ifcopenshell.api.run("root.create_entity", f, ifc_class="IfcWall", name=nome)
    ifcopenshell.api.run("geometry.assign_representation", f, product=w, representation=rep)
    posicionar(w, x, y, 0.0, ang)
    ifcopenshell.api.run("spatial.assign_container", f, products=[w], relating_structure=andar)
    ifcopenshell.api.run("type.assign_type", f, related_objects=[w], relating_type=wt)
    ifcopenshell.api.run("material.assign_material", f, products=[w], material=uso)
    q = ifcopenshell.api.run("pset.add_qto", f, product=w, name="Qto_WallBaseQuantities")
    ifcopenshell.api.run("pset.edit_qto", f, qto=q, properties={
        "Length": comprimento, "Height": H, "Width": espessura,
        "NetVolume": round(comprimento * H * espessura, 3),
        "NetSideArea": comprimento * H})
    return w


wt_ext, cam_ext, uso_ext = tipo_parede("Alvenaria 14 externa", E_EXT, "Bloco cerâmico 14")
wt_int, cam_int, uso_int = tipo_parede("Alvenaria 9 interna", E_INT, "Bloco cerâmico 9")

w1 = parede("Parede Frontal", L, E_EXT, wt_ext, uso_ext, 0.0, 0.0, 0.0)
parede("Parede Fundos", L, E_EXT, wt_ext, uso_ext, 0.0, P - E_EXT, 0.0)
parede("Parede Esquerda", P, E_EXT, wt_ext, uso_ext, 0.0, 0.0, np.pi / 2)
w4 = parede("Parede Direita", P, E_EXT, wt_ext, uso_ext, L - E_EXT, 0.0, np.pi / 2)
parede("Divisória Interna", 6.0, E_INT, wt_int, uso_int, 2.0, 4.0, 0.0)

# abertura real de porta (0,90 x 2,10) na parede frontal, com a porta preenchendo
# IfcOpeningElement não tem OverallWidth/OverallHeight no IFC4:
# a medida mora nas quantidades (Qto) do próprio elemento de abertura.
abertura = f.create_entity("IfcOpeningElement", GlobalId=ifcopenshell.guid.new(),
                           Name="Abertura Porta Entrada")
qa = ifcopenshell.api.run("pset.add_qto", f, product=abertura, name="Qto_OpeningBaseQuantities")
ifcopenshell.api.run("pset.edit_qto", f, qto=qa, properties={"Width": 0.90, "Height": 2.10})
f.create_entity("IfcRelVoidsElement", GlobalId=ifcopenshell.guid.new(),
                RelatingBuildingElement=w1, RelatedOpeningElement=abertura)
porta = ifcopenshell.api.run("root.create_entity", f, ifc_class="IfcDoor",
                             name="Porta Entrada")
porta.OverallWidth, porta.OverallHeight = 0.90, 2.10
ifcopenshell.api.run("spatial.assign_container", f, products=[porta],
                     relating_structure=andar)

# janela sem abertura modelada: fica registrada como vão presumido
jan = ifcopenshell.api.run("root.create_entity", f, ifc_class="IfcWindow",
                           name="Janela Sala")
ifcopenshell.api.run("spatial.assign_container", f, products=[jan],
                     relating_structure=andar)

rep_laje = ifcopenshell.api.run(
    "geometry.add_slab_representation", f, context=corpo, depth=E_LAJE,
    polyline=[(0, 0), (L, 0), (L, P), (0, P), (0, 0)])
laje = ifcopenshell.api.run("root.create_entity", f, ifc_class="IfcSlab", name="Laje Térreo")
ifcopenshell.api.run("geometry.assign_representation", f, product=laje,
                     representation=rep_laje)
posicionar(laje, 0.0, 0.0, -E_LAJE)
ifcopenshell.api.run("spatial.assign_container", f, products=[laje],
                     relating_structure=andar)
q = ifcopenshell.api.run("pset.add_qto", f, product=laje, name="Qto_SlabBaseQuantities")
ifcopenshell.api.run("pset.edit_qto", f, qto=q, properties={
    "Width": P, "Length": L, "Depth": E_LAJE,
    "NetVolume": round(L * P * E_LAJE, 3), "GrossArea": L * P})

f.write(str(SAIDA))
print("IFC com tipos:", SAIDA)
