"""
gerar_exemplo.py — Cria um IFC pequeno de teste (4 paredes, laje, pilar, porta,
janela) para exercitar o extrator sem precisar de Revit.

Serve para você ver o formato que um modelo real entrega: o Revit exporta
justamente esses conjuntos Qto_*, com as quantidades já medidas.
"""
import ifcopenshell
import ifcopenshell.api

f = ifcopenshell.api.run("project.create_file", version="IFC4")
projeto = ifcopenshell.api.run("root.create_entity", f, ifc_class="IfcProject",
                               name="Casa Teste 80m2")
ifcopenshell.api.run("unit.assign_unit", f)
model = ifcopenshell.api.run("context.add_context", f, context_type="Model")
corpo = ifcopenshell.api.run("context.add_context", f, context_type="Model",
                             context_identifier="Body", target_view="MODEL_VIEW",
                             parent=model)

site = ifcopenshell.api.run("root.create_entity", f, ifc_class="IfcSite", name="Terreno")
edificio = ifcopenshell.api.run("root.create_entity", f, ifc_class="IfcBuilding",
                                name="Casa")
andar = ifcopenshell.api.run("root.create_entity", f, ifc_class="IfcBuildingStorey",
                             name="Térreo")
ifcopenshell.api.run("aggregate.assign_object", f, relating_object=projeto, products=[site])
ifcopenshell.api.run("aggregate.assign_object", f, relating_object=site, products=[edificio])
ifcopenshell.api.run("aggregate.assign_object", f, relating_object=edificio, products=[andar])


def qto(elemento, nome_qto, valores):
    q = ifcopenshell.api.run("pset.add_qto", f, product=elemento, name=nome_qto)
    ifcopenshell.api.run("pset.edit_qto", f, qto=q, properties=valores)


# 4 paredes de alvenaria: 5,00 x 2,80 x 0,14 m  -> 1,96 m3 e 28 m2 por face bruta
for i, nome in enumerate(("Parede Frontal", "Parede Fundos", "Parede Direita",
                          "Parede Esquerda"), start=1):
    w = ifcopenshell.api.run("root.create_entity", f, ifc_class="IfcWall", name=nome)
    rep = ifcopenshell.api.run("geometry.add_wall_representation", f, context=corpo,
                               length=5000, height=2800, thickness=140)
    ifcopenshell.api.run("geometry.assign_representation", f, product=w, representation=rep)
    ifcopenshell.api.run("spatial.assign_container", f, products=[w],
                         relating_structure=andar)
    qto(w, "Qto_WallBaseQuantities",
        {"Length": 5.0, "Height": 2.8, "Width": 0.14,
         "NetVolume": 1.96, "NetSideArea": 14.0, "GrossSideArea": 14.0})

# laje: 8,00 x 10,00 x 0,12 m -> 9,6 m3 e 80 m2
# (sem geometria: para orçamento o que manda é o conjunto Qto_*, que é o que o
#  Revit exporta; a geometria serve para visualizar, não para medir)
laje = ifcopenshell.api.run("root.create_entity", f, ifc_class="IfcSlab", name="Laje Térreo")
ifcopenshell.api.run("spatial.assign_container", f, products=[laje], relating_structure=andar)
qto(laje, "Qto_SlabBaseQuantities",
    {"Width": 8.3, "Length": 10.3, "Depth": 0.12, "NetVolume": 9.6, "GrossArea": 80.0})

# pilar: 0,20 x 0,30 x 2,80 m -> 0,168 m3
pilar = ifcopenshell.api.run("root.create_entity", f, ifc_class="IfcColumn", name="P1")
ifcopenshell.api.run("spatial.assign_container", f, products=[pilar], relating_structure=andar)
qto(pilar, "Qto_ColumnBaseQuantities", {"NetVolume": 0.168})

# esquadrias: contagem, sem volume
porta = ifcopenshell.api.run("root.create_entity", f, ifc_class="IfcDoor", name="Porta Entrada")
ifcopenshell.api.run("spatial.assign_container", f, products=[porta], relating_structure=andar)
janela = ifcopenshell.api.run("root.create_entity", f, ifc_class="IfcWindow", name="Janela Sala")
ifcopenshell.api.run("spatial.assign_container", f, products=[janela], relating_structure=andar)

f.write(r"C:\Users\amdre\Dev\bim_orcamento\casa_teste.ifc")
print("gerado: casa_teste.ifc")
