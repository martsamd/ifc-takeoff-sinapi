"""
casa_vaos.py — Casa de teste com aberturas POSICIONADAS.

O IFC anterior tinha porta e janela sem lugar na parede: dava para saber que
existe um vão de 0,90 m, mas não onde. Sem posição não há verga, contraverga
nem fiada interrompida.

Aqui cada abertura tem ObjectPlacement (centro na base) e quantidades de
largura e altura. O motor lê a posição e projeta no eixo da parede.

Convenção de modelagem, declarada: o ponto de inserção da abertura é o CENTRO
da base dela. É a convenção mais comum no Revit.
"""
from __future__ import annotations

import ifcopenshell
import ifcopenshell.api
import numpy as np
from pathlib import Path

AQUI = Path(__file__).parent
SAIDA = AQUI / "casa_vaos.ifc"

L, P, H = 10.0, 8.0, 2.8
E_EXT, E_INT, E_LAJE = 0.14, 0.09, 0.12

f = ifcopenshell.api.run("project.create_file", version="IFC4")
proj = ifcopenshell.api.run("root.create_entity", f, ifc_class="IfcProject",
                            name="Casa com vãos posicionados")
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
    wt = f.create_entity("IfcWallType", GlobalId=ifcopenshell.guid.new(),
                         Name=nome, PredefinedType="STANDARD")
    mat = f.create_entity("IfcMaterial", Name=material)
    camada = f.create_entity("IfcMaterialLayer", Material=mat, LayerThickness=espessura_m)
    layerset = f.create_entity("IfcMaterialLayerSet", MaterialLayers=[camada],
                               LayerSetName=nome)
    uso = f.create_entity("IfcMaterialLayerSetUsage", ForLayerSet=layerset,
                          LayerSetDirection="AXIS2", DirectionSense="POSITIVE",
                          OffsetFromReferenceLine=0.0)
    return wt, uso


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


def vao(parede_alvo, nome, centro_along, largura, altura, peitoril, porta=False):
    """
    Cria a abertura e o elemento que a preenche.

    centro_along = distância do início da parede até o CENTRO da abertura.
    peitoril     = altura da base da abertura (0 para porta).
    """
    abertura = f.create_entity("IfcOpeningElement", GlobalId=ifcopenshell.guid.new(),
                               Name=nome)
    # posição: o ponto de inserção é o centro da base, no espaço do mundo
    if abs(parede_alvo["ang"]) < 1e-6:                  # parede ao longo de X
        px = parede_alvo["x"] + centro_along
        py = parede_alvo["y"] + parede_alvo["esp"] / 2
    else:                                               # parede ao longo de Y
        px = parede_alvo["x"] + parede_alvo["esp"] / 2
        py = parede_alvo["y"] + centro_along
    posicionar(abertura, px, py, peitoril)

    qa = ifcopenshell.api.run("pset.add_qto", f, product=abertura,
                              name="Qto_OpeningBaseQuantities")
    ifcopenshell.api.run("pset.edit_qto", f, qto=qa, properties={
        "Width": largura, "Height": altura,
        "Depth": parede_alvo["esp"], "Area": round(largura * altura, 3)})

    f.create_entity("IfcRelVoidsElement", GlobalId=ifcopenshell.guid.new(),
                    RelatingBuildingElement=parede_alvo["el"],
                    RelatedOpeningElement=abertura)

    classe = "IfcDoor" if porta else "IfcWindow"
    elem = ifcopenshell.api.run("root.create_entity", f, ifc_class=classe, name=nome)
    elem.OverallWidth, elem.OverallHeight = largura, altura
    posicionar(elem, px, py, peitoril)
    ifcopenshell.api.run("spatial.assign_container", f, products=[elem],
                         relating_structure=andar)
    f.create_entity("IfcRelFillsElement", GlobalId=ifcopenshell.guid.new(),
                    RelatingOpeningElement=abertura, RelatedBuildingElement=elem)
    return abertura


wt_ext, uso_ext = tipo_parede("Alvenaria 14 externa", E_EXT, "Bloco cerâmico 14")
wt_int, uso_int = tipo_parede("Alvenaria 9 interna", E_INT, "Bloco cerâmico 9")

frontal = {"el": parede("Parede Frontal", L, E_EXT, wt_ext, uso_ext, 0.0, 0.0, 0.0),
           "x": 0.0, "y": 0.0, "ang": 0.0, "esp": E_EXT}
direita = {"el": parede("Parede Direita", P, E_EXT, wt_ext, uso_ext, L - E_EXT, 0.0, np.pi / 2),
           "x": L - E_EXT, "y": 0.0, "ang": np.pi / 2, "esp": E_EXT}
parede("Parede Fundos", L, E_EXT, wt_ext, uso_ext, 0.0, P - E_EXT, 0.0)
parede("Parede Esquerda", P, E_EXT, wt_ext, uso_ext, 0.0, 0.0, np.pi / 2)
parede("Divisória Interna", 6.0, E_INT, wt_int, uso_int, 2.0, 4.0, 0.0)

# porta de entrada: 0,90 x 2,10, centro a 2,00 m do início da frontal
vao(frontal, "Porta Entrada", centro_along=2.00, largura=0.90, altura=2.10,
    peitoril=0.0, porta=True)
# janela da sala: 1,20 x 1,20, peitoril 1,00, centro a 6,50 m
vao(frontal, "Janela Sala", centro_along=6.50, largura=1.20, altura=1.20,
    peitoril=1.00)
# janela do quarto, na parede direita: 1,00 x 1,00, peitoril 1,10
vao(direita, "Janela Quarto", centro_along=4.00, largura=1.00, altura=1.00,
    peitoril=1.10)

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
print("IFC com vãos posicionados:", SAIDA)
