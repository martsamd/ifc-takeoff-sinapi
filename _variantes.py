"""
Gera variantes do IFC real, cada uma com uma informação faltando (ou presente),
e mede o que o motor faz em cada caso — sem ninguém olhando.

É o teste da pergunta certa: não "o motor mede?", mas "o motor percebe quando
não dá para medir?".
"""
import json
import os
import shutil
import sys

import numpy as np
import ifcopenshell
import ifcopenshell.geom
import ifcopenshell.guid

BASE = "validacao/vivienda/VIVIENDA.ifc"
DIR = "validacao/vivienda/variantes"


def volume(elem) -> float:
    """Volume de malha fechada pelo teorema da divergência."""
    cfg = ifcopenshell.geom.settings()
    cfg.set("use-world-coords", True)
    _shp = ifcopenshell.geom.create_shape(cfg, elem)      # Shape vivo
    shp = _shp.geometry
    v = np.array(shp.verts, dtype=float).reshape(-1, 3)
    f = np.array(shp.faces, dtype=int).reshape(-1, 3)
    a, b, c = v[f[:, 0]], v[f[:, 1]], v[f[:, 2]]
    return abs(float(np.einsum("ij,ij->i", a, np.cross(b, c)).sum() / 6.0))


def salvar(m, nome: str) -> str:
    os.makedirs(DIR, exist_ok=True)
    caminho = os.path.join(DIR, nome)
    m.write(caminho)
    return caminho


def sem_vaos():
    m = ifcopenshell.open(BASE)
    for rel in m.by_type("IfcRelVoidsElement"):
        m.remove(rel)
    for v in m.by_type("IfcOpeningElement"):
        m.remove(v)
    return salvar(m, "sem_vaos.ifc")


def sem_material():
    m = ifcopenshell.open(BASE)
    for rel in m.by_type("IfcRelAssociatesMaterial"):
        m.remove(rel)
    return salvar(m, "sem_material.ifc")


def sem_lajes():
    m = ifcopenshell.open(BASE)
    for rel in m.by_type("IfcSlab"):
        m.remove(rel)
    return salvar(m, "sem_lajes.ifc")


def com_volume():
    """Acrescenta Qto de volume às lajes — o cenário 'o Revit exportou certo'."""
    m = ifcopenshell.open(BASE)
    lajes = sorted(m.by_type("IfcSlab"), key=lambda e: (e.Name or ""))
    vistos: dict[tuple, str] = {}
    total, novos = 0.0, 0
    for l in lajes:
        try:
            vol = volume(l)
        except Exception as e:                      # noqa: BLE001
            print("  falhou volume", l.GlobalId, e)
            continue
        # dedupe por volume E centroide: laje igual em pavimento diferente tem
        # o mesmo volume e NAO e duplicata. Descartar so por volume tirou 13 de
        # 39 lajes e subestimou o concreto.
        cfg = ifcopenshell.geom.settings()
        cfg.set("use-world-coords", True)
        _s = ifcopenshell.geom.create_shape(cfg, l)       # Shape vivo
        vv = np.array(_s.geometry.verts, dtype=float).reshape(-1, 3)
        cz = round(float(vv[:, 2].mean()), 2)
        cx = round(float(vv[:, 0].mean()), 2)
        chave = (round(vol, 3), cz, cx)
        if chave in vistos:
            continue
        vistos[chave] = l.GlobalId
        q = m.create_entity("IfcQuantityVolume", Name="NetVolume",
                            Description=None, Unit=None, VolumeValue=float(chave[0]))
        qto = m.create_entity("IfcElementQuantity",
                              GlobalId=ifcopenshell.guid.new(),
                              OwnerHistory=None, Name="Qto_SlabBaseQuantities",
                              MethodOfMeasurement=None, Quantities=[q])
        m.create_entity("IfcRelDefinesByProperties",
                        GlobalId=ifcopenshell.guid.new(), OwnerHistory=None,
                        Name=None, Description=None, RelatedObjects=[l],
                        RelatingPropertyDefinition=qto)
        total += chave[0]
        novos += 1
    caminho = salvar(m, "com_volumes.ifc")
    return caminho, novos, len(lajes), total


if __name__ == "__main__":
    from conferencia import conferir
    from analitico import orcar
    from decimal import Decimal

    casos = [("original", BASE)]
    casos.append(("sem vaos", sem_vaos()))
    casos.append(("sem material de parede", sem_material()))
    casos.append(("sem lajes", sem_lajes()))
    caminho, novos, total_lajes, vol = com_volume()
    print(f"com volumes: {novos} lajes com Qto de {total_lajes} "
          f"(descartadas {total_lajes - novos} por geometria repetida), "
          f"volume {vol:.1f} m3")
    casos.append(("com volume nas lajes", caminho))

    print()
    print(f"{'caso':<26} {'bloq':>4} {'alertas':<38} veredito")
    print("-" * 100)
    tabela = []
    for nome, arq in casos:
        r = conferir(arq)
        codigos = ", ".join(a["codigo"] for a in r["achados"]
                            if a["nivel"] == "ALERTA") or "-"
        bloq = [a["codigo"] for a in r["achados"] if a["nivel"] == "BLOQUEIA"]
        veredito = "RECUSA" if bloq else "ORCA"
        print(f"{nome:<26} {r['bloqueia']:>4} {codigos[:38]:<38} {veredito}"
              f"{'  ' + ', '.join(bloq) if bloq else ''}")
        try:
            o = orcar(arq, "SP", Decimal("25"))
            tabela.append({"caso": nome, "bloqueia": bloq, "alertas": codigos,
                           "total": o["total"], "volume": o["volume_concreto"],
                           "blocos_m2": o["area_liquida"]})
            print(f"{'':<26} {'':>4} {'':<38} R$ {o['total']:>12,.2f}   "
                  f"concreto {o['volume_concreto']:>7.1f} m3")
        except Exception as e:                       # noqa: BLE001
            print(f"{'':<26} erro no orcamento: {type(e).__name__}: {e}")
        print()

    with open(os.path.join(DIR, "resultado.json"), "w", encoding="utf-8") as fh:
        json.dump(tabela, fh, ensure_ascii=False, indent=2)
