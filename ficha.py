"""
ficha.py — Lê do IFC o que a geometria carrega e pede só o que ela não carrega.

Regra de ouro: nada de adivinhar o que o modelo diz.

  DO IFC                            DA FICHA (memorial)
  ---------------------------------  ------------------------------------------
  tipo de parede (IfcWallType)       acabamento: chapisco/massa por face
  espessura (camada de material)     gesso sim/não
  área de cada parede                bloco, quando a espessura não decide
  vãos (IfcOpeningElement)           cara de parede: interna/externa
  porta e janela (largura/altura)

Uma parede de 14 cm implica bloco 14x19x29 — isso é regra de mercado, não
invenção. Mas se o modelo diz 12,5 cm (drywall) ou 19 cm, a regra acompanha.
Se o modelo não diz nada, a ficha decide e a origem fica registrada como
"ficha", nunca como "modelo".
"""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path

import ifcopenshell
import numpy as _np

from unidades import escala_do_ifc, metros_para_cm

import alvenaria

# espessura (cm) -> bloco cerâmico correspondente
BLOCO_POR_ESPESSURA = alvenaria.BLOCO_POR_ESPESSURA

PADRAO_ACABAMENTO = {
    "chapisco": 2,      # faces com chapisco
    "massa": 2,         # faces com massa única / reboco
    "gesso": False,     # gesso liso na face interna
}


def _materiais_da_parede(w) -> list[tuple[str, float]]:
    """[(nome do material, espessura em cm)] das camadas da parede."""
    saida: list[tuple[str, float]] = []
    for r in (getattr(w, "HasAssociations", None) or []):
        if not r.is_a("IfcRelAssociatesMaterial"):
            continue
        mat = r.RelatingMaterial
        ls = mat.ForLayerSet if mat.is_a("IfcMaterialLayerSetUsage") else mat
        if hasattr(ls, "MaterialLayers"):
            for l in (ls.MaterialLayers or []):
                if l.Material:
                    saida.append((l.Material.Name, (l.LayerThickness or 0) * 100))
    return saida


def _nome_do_tipo(w) -> str:
    """ObjectType ou nome do IfcWallType: usado quando o material não é declarado."""
    t = getattr(w, "ObjectType", "") or ""
    if t:
        return t
    for r in (getattr(w, "IsTypedBy", None) or []):
        nome = getattr(r.RelatingType, "Name", "") or getattr(r.RelatingType, "ElementType", "")
        if nome:
            return nome
    return ""


@dataclass
class Grupo:
    """Um tipo de parede do projeto — é a unidade de orçamento e de ficha."""
    nome: str
    paredes: int = 0
    area_bruta: float = 0.0
    area_vaos: float = 0.0
    espessura_cm: float | None = None
    origem_espessura: str = "indefinida"     # material | geometria | ficha
    unidade: str = "METRE"                   # unidade declarada no arquivo
    bloco: str = ""
    vaos_detectados: int = 0
    vaos_presumidos: int = 0
    sem_medida: int = 0            # paredes sem área: geometria não mediu
    paredes_vao_excedido: int = 0  # paredes com vão maior que a própria área
    area_vao_excedido: float = 0.0
    vaos: list = field(default_factory=list)      # medidas reais do modelo
    acabamento: dict = field(default_factory=lambda: dict(PADRAO_ACABAMENTO))
    materiais: list = field(default_factory=list)   # [(nome_material, espessura_cm)]
    nome_tipo: str = ""                              # ObjectType / nome do IfcWallType
    predefined: str = ""                             # IfcWall.PredefinedType

    @property
    def area_liquida(self) -> float:
        return max(self.area_bruta - self.area_vaos, 0.0)


def _espessura_da_parede(w, escala: float = 1.0) -> float | None:
    """Camada de material, em cm. É a fonte mais confiável quando existe."""
    for rel in getattr(w, "HasAssociations", []) or []:
        mat = getattr(rel, "RelatingMaterial", None)
        if mat is None:
            continue
        if mat.is_a("IfcMaterialLayerSetUsage"):
            mat = mat.ForLayerSet
        if mat.is_a("IfcMaterialLayerSet"):
            total = sum(l.LayerThickness or 0 for l in mat.MaterialLayers) * escala
            if total:
                return round(total * 100, 1)
    # sem camada: deriva do volume / área lateral
    return None


def _area_da_parede(w, escala: float = 1.0, med: dict | None = None) -> float:
    """
    Área lateral da parede, em m².

    Prefere a quantidade LÍQUIDA do IFC (NetSideArea) e CONFERE contra a
    geometria medida. Duas armadilhas reais, nesta ordem:

      1. somar "SideArea" por substring pegava NetSideArea E GrossSideArea, e a
         parede era contada duas vezes;
      2. arquivo com unidade trocada traz Qto já em m², e aplicar escala² de
         milímetro zerava a área — quatro paredes de 14 m² somaram 0,0 m².

    Por isso: um único nome explícito, dois candidatos (unidade do arquivo ou
    SI) e a geometria como árbitro. Quantidade que discorda da geometria por
    mais de 2x não é usada — geometria é medida, quantidade é declarada.
    """
    geom = (float(med["comprimento"]) * float(med["altura"])) if med else 0.0

    lado = None
    for rel in getattr(w, "IsDefinedBy", []) or []:
        qto = getattr(rel, "RelatingPropertyDefinition", None)
        if qto is None or not qto.is_a("IfcElementQuantity"):
            continue
        for q in qto.Quantities:
            if q.is_a("IfcQuantityArea") and (q.Name or "") == "NetSideArea":
                lado = float(q.AreaValue or 0)
    if not lado:
        return geom

    if geom > 0:
        candidatos = (lado, lado * escala ** 2)
        melhor = min(candidatos, key=lambda a: abs(a - geom))
        return melhor if abs(melhor - geom) <= geom else geom
    return lado * escala ** 2 if escala != 1.0 else lado


def vao_cabe_na_parede(largura_m: float, altura_m: float, med: dict) -> bool:
    """False quando o vão é maior que a parede que ele deveria vazar.

    Um IfcOpeningElement não pode ser mais largo nem mais alto que o elemento
    que ele vaza. Quando é, o export vinculou um vazio de vários elementos a uma
    parede só (Ifc4_Revit_ARC: parede de 4,541 x 2,70 m com vão de 12,446 x
    3,90 m) ou a medida está errada. Deduzir isso zera a área e a parede some do
    orçamento.

    Regra única, usada pelo orçamento (ficha.detectar) e pela auditoria
    (fase5.py): duas cópias da mesma regra divergem, e aí o auditor mede uma
    coisa e o motor cobra outra.
    """
    if not med:
        return True
    return (largura_m <= med["comprimento"] * 1.02
            and altura_m <= med["altura"] * 1.02)


def _vaos_por_parede(f, escala: float = 1.0) -> dict[str, list[dict]]:
    """
    Vãos reais, ligados à parede por IfcRelVoidsElement.

    A medida vem do mesmo lugar que o plano de execução usa
    (execucao._medidas_da_abertura), para as duas camadas do relatório não
    divergirem — orçamento com um vão e plano de fiadas com outro é pior que
    não ter vão nenhum.

    A escala entra: abertura medida por atributo ou por IfcQuantity vem na
    unidade do arquivo. Sem passá-la, um modelo em milímetros declara vãos em
    mm², a área do vão supera a da parede e a parede inteira sai do orçamento
    (Ifc4_SampleHouse.ifc: 79,74 m² de parede contra 12.579.500 "m²" de vão).

    O que não tem medida em nenhum dos três níveis vira 'presumido' e é
    contado, para não passar como medido.
    """
    from geometria import (medidas_do_elemento, retangulo_da_parede,
                           sobreposicao_vao, vertices_mundo)

    saida: dict[str, list[dict]] = {}
    medidas_parede: dict[str, dict] = {}
    for rel in getattr(f, "by_type", lambda *_: [])(("IfcRelVoidsElement")) or []:
        parede = getattr(rel, "RelatingBuildingElement", None)
        abertura = getattr(rel, "RelatedOpeningElement", None)
        if parede is None or abertura is None:
            continue
        medidas = medidas_do_elemento(abertura, escala)
        if not medidas:
            continue
        larg, alt = medidas
        if parede.GlobalId not in medidas_parede:
            vp = vertices_mundo(parede)
            medidas_parede[parede.GlobalId] = (
                retangulo_da_parede(vp, escala) if vp is not None else {})
        med_parede = medidas_parede[parede.GlobalId]
        # Área efetiva = interseção com a parede. Vão maior que a parede existe
        # e é legítimo (atravessa vários elementos); deduzir o vão inteiro em
        # cada uma delas apaga as paredes.
        area_efetiva = sobreposicao_vao(vertices_mundo(abertura), med_parede)
        if area_efetiva is None:          # não deu para calcular: usa o medido
            area_efetiva = larg * alt
        saida.setdefault(parede.GlobalId, []).append(
            {"largura_m": round(larg, 2), "altura_m": round(alt, 2),
             "area_efetiva_m2": area_efetiva})
    return saida


def detectar(caminho_ifc: str) -> list[Grupo]:
    """Agrupa as paredes por tipo e devolve o que o modelo sabe sobre cada tipo."""
    f = ifcopenshell.open(caminho_ifc)
    escala, unidade = escala_do_ifc(f)
    vaos = _vaos_por_parede(f, escala)
    grupos: dict[str, Grupo] = {}

    # by_type("IfcWall") já inclui IfcWallStandardCase (subtipo). Somar os dois
    # duplicava cada parede do modelo — 34 paredes onde existiam 17.
    vistos = set()
    for w in f.by_type("IfcWall"):
        if w.GlobalId in vistos:
            continue
        vistos.add(w.GlobalId)
        tipo = ""
        for rel in getattr(w, "IsTypedBy", []) or []:
            tipo = getattr(rel.RelatingType, "Name", "") or ""
        esp = _espessura_da_parede(w, escala)
        origem_esp = "material" if esp else None
        med = None
        try:
            import ifcopenshell.geom as _g
            from geometria import retangulo_da_parede
            cfg = _g.settings(); cfg.set("use-world-coords", True)
            # 1) a representacao "Axis" e uma curva de 2 pontos: create_shape
            #    nela devolve geometria sem area. O que se mede e o "Body".
            rep = None
            if w.Representation:
                for r in w.Representation.Representations:
                    if r.RepresentationIdentifier in ("Body", "Facetation"):
                        rep = r
                        break
            # 2) o Shape precisa continuar vivo: create_shape(...).geometry num
            #    temporario e coletado antes da leitura e devolve lista vazia —
            #    a parede entrava com 0,0 m2 sem erro nenhum, e o total saia
            #    menor que o real com cara de orcamento fechado.
            shp = _g.create_shape(cfg, w, repr=rep) if rep is not None else None
            if shp is not None:
                verts = _np.array(shp.geometry.verts, dtype=float).reshape(-1, 3)
                med = retangulo_da_parede(verts, escala)   # em metros, sempre
        except Exception:                          # noqa: BLE001
            med = None
        if esp is None and med and med["espessura"] > 0.02:
            # sem camada de material declarada: a espessura está na geometria.
            # Antes ficava "indefinida" em 14 paredes cuja medida o motor já
            # tinha na mão — e espessura indefinida muda o bloco e o preço.
            esp = metros_para_cm(med["espessura"])
            origem_esp = "geometria"
        area = _area_da_parede(w, escala, med)
        if not tipo:
            tipo = f"Parede {esp:.0f} cm" if esp else "Parede sem tipo"
        g = grupos.setdefault(tipo, Grupo(nome=tipo))
        g.paredes += 1
        if not g.materiais:
            g.materiais = _materiais_da_parede(w)
        if not g.nome_tipo:
            g.nome_tipo = _nome_do_tipo(w)
        if not g.predefined:
            g.predefined = getattr(w, "PredefinedType", "") or ""
        g.area_bruta += area
        if area <= 0:
            # parede contada e nao medida: nao pode virar 0,0 m2 em silencio
            g.sem_medida += 1
        if esp and g.espessura_cm is None:
            g.espessura_cm, g.origem_espessura = esp, origem_esp
        for v in vaos.get(w.GlobalId, []):
            bruta_v = v["largura_m"] * v["altura_m"]
            efetiva = v.get("area_efetiva_m2")
            if efetiva is None:
                efetiva = bruta_v
            # Vão maior que a parede existe e é legítimo (atravessa vários
            # elementos). Deduz-se só a interseção, e o recorte é declarado —
            # deduzir o vão inteiro em cada parede que ele toca apaga paredes
            # (Ifc4_Revit_ARC: uma de 4,541 x 2,70 m recebia vão de 12,446 m).
            if bruta_v > 0 and efetiva < bruta_v * 0.98:
                g.paredes_vao_excedido += 1
                g.area_vao_excedido += bruta_v - efetiva
            g.area_vaos += efetiva
            g.vaos_detectados += 1
            g.vaos.append(v)

    # porta e janela sem abertura modelada: presume o padrão e registra como tal
    presumidos = [o for o in f.by_type("IfcDoor") + f.by_type("IfcWindow")
                  if not any(o.GlobalId == x.GlobalId for x in ())] if False else None
    portas = len(f.by_type("IfcDoor")) + len(f.by_type("IfcWindow"))
    detectados = sum(g.vaos_detectados for g in grupos.values())
    sobrando = max(portas - detectados, 0)

    for g in grupos.values():
        g.unidade = unidade          # registra de onde veio a escala

    lista = sorted(grupos.values(), key=lambda g: -g.area_bruta)
    if sobrando and lista:
        alvo = lista[0]
        alvo.vaos_presumidos = sobrando
        alvo.area_vaos += sobrando * 1.89        # 0,90x2,10 porta

    for g in lista:
        if g.espessura_cm is None:
            g.origem_espessura = "indefinida"
        else:
            arred = min(BLOCO_POR_ESPESSURA, key=lambda e: abs(e - g.espessura_cm))
            g.bloco = BLOCO_POR_ESPESSURA.get(arred, "14x19x29")
        if not g.bloco:
            g.bloco = "14x19x29"      # premissa explícita; a ficha pode trocar
        g.area_bruta = round(g.area_bruta, 2)
        g.area_vaos = round(g.area_vaos, 2)
    return lista


def aplica_ficha(grupos: list[Grupo], ficha: dict) -> list[Grupo]:
    """Sobrepõe o que o memorial define, mantendo a origem registrada."""
    por_tipo = (ficha or {}).get("paredes") or {}
    padrao = (ficha or {}).get("padrao") or {}
    for g in grupos:
        regra = por_tipo.get(g.nome) or padrao or {}
        if "bloco" in regra:
            g.bloco = regra["bloco"]
            if g.origem_espessura == "indefinida":
                g.origem_espessura = "ficha"
        for chave in ("chapisco", "massa", "gesso"):
            if chave in regra:
                g.acabamento[chave] = regra[chave]
    return grupos


def salvar_ficha(grupos: list[Grupo], destino: str) -> Path:
    p = Path(destino)
    p.write_text(json.dumps(
        {"paredes": {g.nome: {"bloco": g.bloco, **g.acabamento} for g in grupos}},
        ensure_ascii=False, indent=2), encoding="utf-8")
    return p


def ficha_exemplo() -> dict:
    return {
        "obra": "Residência — exemplo",
        "paredes": {
            "Alvenaria 14 externa": {"bloco": "14x19x29", "chapisco": 2, "massa": 2, "gesso": False},
            "Alvenaria 9 interna": {"bloco": "9x19x29", "chapisco": 2, "massa": 1, "gesso": True},
            "Drywall": {"bloco": "9x19x29", "chapisco": 0, "massa": 0, "gesso": False},
        },
        "padrao": dict(PADRAO_ACABAMENTO),
    }


if __name__ == "__main__":
    import sys
    alvo = sys.argv[1] if len(sys.argv) > 1 else "casa_completa.ifc"
    for g in detectar(alvo):
        print(f"{g.nome:<24} {g.paredes:>2} paredes  {g.area_bruta:>8.2f} m²  "
              f"esp {g.espessura_cm} ({g.origem_espessura})  bloco {g.bloco}  "
              f"vãos {g.vaos_detectados} no modelo / {g.vaos_presumidos} presumidos")
