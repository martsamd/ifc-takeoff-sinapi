"""
execucao.py — Do modelo IFC para a instrução de obra, com vãos, vergas e
contravergas.

O orçamento responde "quanto custa". Este módulo responde "o que fazer, em que
ordem, e onde" — que é o que um pedreiro, um conferente ou um robô precisa.

Entrega:
  1. geometria de cada parede em coordenadas de obra
  2. sequência de execução com o critério explicitado
  3. vãos com posição: offset na parede, largura, peitoril e topo
  4. fiada por fiada, com as fiadas INTERROMPIDAS pelos vãos
  5. verga sobre cada vão e contraverga sob cada janela, com apoio de 30 cm
  6. planta com numeração

Premissas declaradas, não escondidas:
  - parede ortogonal (X ou Y); a inclinada é marcada, não forçada num eixo
  - ponto de inserção da abertura = centro da base (convenção do Revit)
  - apoio de verga/contraverga = 30 cm em cada lado (usual em alvenaria)
"""
from __future__ import annotations

import csv
import json
import math
from pathlib import Path

import ifcopenshell
import ifcopenshell.geom
import numpy as np

from geometria import medidas_da_abertura, retangulo_da_parede
from unidades import escala_do_ifc

JUNTA_CM = 1.0
APOIO_M = 0.30
LARG_VERGA, ALT_VERGA = 0.14, 0.19     # canaleta 14x19 embutida na parede
ACO_VERGA_KG_M = 0.917                 # 1 fio de 10 mm + estribos


def ancoragem(fck: float = 25, phi_mm: float = 10.0, gancho: bool = False) -> dict:
    """
    Comprimento de ancoragem do vergalhão, pela NBR 6118:2014 (item 9.3).

    Atenção à confusão que este código existe para evitar: APOIO e ANCORAGEM
    são coisas diferentes.

      apoio     = quanto a canaleta penetra na alvenaria ao lado do vão
                  (transmite a carga vertical; usual 30 cm)
      ancoragem = quanto o vergalhão precisa entrar DEPOIS do ponto onde a
                  tração é máxima, para não deslizar (lb da NBR 6118)

    Com 30 cm de canaleta e barra reta, a ancoragem fica curta: o vergalhão
    escorrega, a tração vai para a alvenaria e aparece a trinca diagonal no
    canto da abertura — exatamente o que se vê em obra.
    """
    fctm = 0.3 * fck ** (2 / 3)
    fctk_inf = 0.7 * fctm
    fctd = fctk_inf / 1.4
    fbd = 2.25 * fctd                       # barra nervurada, boa aderência
    fyd = 500 / 1.15
    lb_m = (phi_mm / 1000) / 4 * (fyd / fbd)
    lb_min = max(0.3 * lb_m, 10 * phi_mm / 1000, 0.10)
    nec = max(lb_m * (0.7 if gancho else 1.0), lb_min)
    return {"phi_mm": phi_mm, "fck": fck, "gancho": gancho,
            "lb_m": round(lb_m, 3), "lb_necessario_m": round(nec, 3),
            "fbd_mpa": round(fbd, 2)}


def _vertices_mundo(f, elemento) -> np.ndarray | None:
    cfg = ifcopenshell.geom.settings()
    cfg.set("use-world-coords", True)
    try:
        shp = ifcopenshell.geom.create_shape(cfg, elemento)
    except Exception:                              # noqa: BLE001
        return None
    v = np.array(shp.geometry.verts, dtype=float)
    return v.reshape(-1, 3) if v.size else None


def _medidas_da_abertura(abertura, escala: float = 1.0) -> tuple[float, float] | None:
    """
    Largura e altura do vão em METROS, em três tentativas, da mais barata à
    mais cara:

      1. atributo do próprio elemento (IfcDoor/IfcWindow têm OverallWidth/Height)
      2. quantidades do elemento (Qto_OpeningBaseQuantities)
      3. geometria em coordenadas de mundo

    Só a geometria já vem em metros; atributo e quantidade vêm na unidade do
    arquivo e por isso levam a escala.

    A terceira tentativa não é luxo. A CoordinationView 2.0 do Revit não exporta
    nenhuma IfcQuantity: sem medir a geometria, este modelo de 49 aberturas
    devolvia zero vãos, a parede aparecia inteira e o orçamento fechava bonito
    e errado.
    """
    larg = getattr(abertura, "OverallWidth", None)
    alt = getattr(abertura, "OverallHeight", None)

    if not (larg and alt):
        for rel in getattr(abertura, "IsDefinedBy", []) or []:
            qto = getattr(rel, "RelatingPropertyDefinition", None)
            if qto is None or not qto.is_a("IfcElementQuantity"):
                continue
            for q in qto.Quantities:
                nome = (q.Name or "").lower()
                if q.is_a("IfcQuantityLength"):
                    if "width" in nome:
                        larg = q.LengthValue
                    if "height" in nome:
                        alt = q.LengthValue
    if larg and alt:
        return float(larg) * escala, float(alt) * escala

    f = getattr(abertura, "file", None)
    if f is None:
        return None
    v = _vertices_mundo(f, abertura)
    if v is None:
        return None
    return medidas_da_abertura(v, escala)


def extrair_paredes(caminho_ifc: str) -> list[dict]:
    f = ifcopenshell.open(caminho_ifc)
    escala, _ = escala_do_ifc(f)
    paredes = []

    for w in f.by_type("IfcWall"):
        v = _vertices_mundo(f, w)
        if v is None or len(v) < 4:
            continue

        tipo = ""
        for rel in getattr(w, "IsTypedBy", []) or []:
            tipo = getattr(rel.RelatingType, "Name", "") or ""

        material = ""
        for rel in getattr(w, "HasAssociations", []) or []:
            mat = getattr(rel, "RelatingMaterial", None)
            if mat is None:
                continue
            if mat.is_a("IfcMaterialLayerSetUsage"):
                mat = mat.ForLayerSet
            if mat.is_a("IfcMaterialLayerSet") and mat.MaterialLayers:
                material = mat.MaterialLayers[0].Material.Name or ""
            elif hasattr(mat, "Name") and mat.Name:
                material = mat.Name

        # create_shape já devolve em METROS, qualquer que seja a unidade
        # declarada no arquivo. Quem precisa de escala é o ATRIBUTO
        # (LayerThickness, quantidades), não a geometria.
        med = retangulo_da_parede(v, escala)
        if not med:
            continue

        paredes.append({
            "id": w.GlobalId[:8],
            "nome": w.Name or "",
            "tipo": tipo or "Parede sem tipo",
            "inicio": med["inicio"],
            "fim": med["fim"],
            "eixo": med["eixo"],
            "angulo": med["angulo"],
            "comprimento": med["comprimento"],
            "altura": med["altura"],
            "espessura": med["espessura"],
            "base": med["base"],
            "ortogonal": med["eixo"] != "obliqua",
            "plausivel": med["plausivel"],
            "material": material,
            # camada de revestimento modelada como parede (1-3 cm): o Revit
            # exporta acabamento assim. Não é alvenaria e não consome bloco.
            "acabamento": med["espessura"] < 0.05,
            "_global_id": w.GlobalId,
        })
    return paredes


def _vaos_da_parede(f, parede: dict, escala: float = 1.0) -> list[dict]:
    """
    Cada abertura ligada a esta parede, com o offset medido do início dela.

    É aqui que o plano deixa de ser estimativa: sem Offset, a fiada não pode
    ser interrompida no lugar certo e a verga não tem onde ficar.
    """
    vaos = []
    for rel in f.by_type("IfcRelVoidsElement"):
        if rel.RelatingBuildingElement.GlobalId != parede["_global_id"]:
            continue
        abertura = rel.RelatedOpeningElement
        medidas = _medidas_da_abertura(abertura, escala)
        if not medidas:
            continue
        largura, altura = medidas

        loc = None
        placement = getattr(abertura, "ObjectPlacement", None)
        if placement is not None:
            # A posição do vão pode estar declarada em relação à PAREDE (padrão
            # do Revit) ou ao pavimento. Ler o RelativePlacement cru dava a
            # coordenada local da parede, não a da obra: numa parede em Y, o
            # offset saía negativo. get_local_placement resolve a cadeia toda
            # e devolve o centro do vão em coordenadas de mundo.
            try:
                from ifcopenshell.util.placement import get_local_placement
                m = get_local_placement(placement)
                loc = (float(m[0][3]) * escala, float(m[1][3]) * escala,
                       float(m[2][3]) * escala)
            except Exception:                      # noqa: BLE001
                loc = None

        offset = None
        if loc is not None and parede["comprimento"] > 0:
            x0, y0 = parede["inicio"]
            x1, y1 = parede["fim"]
            dx, dy = x1 - x0, y1 - y0
            comp = parede["comprimento"]
            # projeta o centro do vão no eixo da parede, a partir do início
            t = ((loc[0] - x0) * dx + (loc[1] - y0) * dy) / (comp * comp)
            if -0.5 <= t <= 1.5:
                offset = round(t * comp - largura / 2, 3)

        # peitoril medido da BASE da parede, não do zero da obra: em pavimento
        # superior o z do mundo é 3,47 m e a janela de 1,0 m aparecia como se
        # começasse no teto.
        peitoril = round(loc[2] - parede["base"], 3) if loc else 0.0

        # Vão que não cabe na parede não é vão: no Revit a própria parede é
        # cortada por laje/escada e esse corte vira IfcOpeningElement do
        # tamanho da parede inteira. Usar isso como vão interromperia a fiada
        # do começo ao fim e a parede sairia com zero blocos.
        confiavel = True
        if largura > parede["comprimento"] + 0.05:
            confiavel = False
        elif offset is None or offset < -0.05 or offset + largura > parede["comprimento"] + 0.05:
            confiavel = False
        vaos.append({
            "nome": abertura.Name or "Vão",
            "largura": round(largura, 3),
            "altura": round(altura, 3),
            "peitoril": peitoril,
            "topo": round(peitoril + altura, 3),
            "offset": offset,
            "posicao_no_modelo": loc is not None,
            "confiavel": confiavel,
        })
    return sorted(vaos, key=lambda v: (v["offset"] if v["offset"] is not None else 9e9))


def sequenciar(paredes: list[dict]) -> list[dict]:
    def chave(p):
        externa = 0 if "extern" in p["tipo"].lower() or p["espessura"] >= 0.13 else 1
        return (0 if p["ortogonal"] else 1, externa, p["inicio"][1], p["inicio"][0])

    ordenadas = sorted(paredes, key=chave)
    for i, p in enumerate(ordenadas, start=1):
        p["sequencia"] = i
        p["criterio"] = ("externa primeiro" if chave(p)[1] == 0 else "interna depois")
    return ordenadas


def _segmentos_livres(comprimento: float, vaos: list[tuple[float, float]]) -> list[tuple[float, float]]:
    """Trechos da fiada que ficam fora dos vãos, já sem sobreposição."""
    if not vaos:
        return [(0.0, comprimento)]
    ordenados = sorted((max(a, 0.0), min(b, comprimento)) for a, b in vaos)
    trechos, atual = [], 0.0
    for a, b in ordenados:
        if a > atual + 1e-6:
            trechos.append((atual, min(a, comprimento)))
        atual = max(atual, b)
    if atual < comprimento - 1e-6:
        trechos.append((atual, comprimento))
    return [(a, b) for a, b in trechos if b - a > 0.01]


def _assentar_trecho(a: float, b: float, fase: float, passo: float) -> list[dict]:
    """
    Assenta um trecho livre da fiada PRESERVANDO a fase da amarração.

    Este é o ponto onde a amarração se perde se o código for ingênuo: ao
    recomeçar depois de um vão, a peça tem de ser cortada até a próxima junta
    da fase da fiada — não um bloco inteiro a partir do vão. Se recomeçar
    inteira, todas as juntas dali para a frente voltam a coincidir com a fiada
    de baixo, e a parede perde a amarração sem que nada pareça errado.

    Tipos de peça:
      inteiro  — bloco de 29 cm com junta
      meio     — meio bloco na ponta da fiada ímpar
      bolacha  — peça cortada: encosta no vão ou fecha o fim da fiada
    """
    pecas = []
    # primeira junta da fase que cai em cima de "a" ou depois dele
    k = math.ceil((a - fase) / passo - 1e-9)
    g = fase + k * passo
    x = a
    if g - a > 1e-6:
        pecas.append({
            "offset": round(a, 3),
            "comprimento": round(g - a, 3),
            "tipo": "meio" if abs((g - a) - fase) < 1e-6 and a < 1e-6 else "bolacha",
            "junto_vao": a > 1e-6,
        })
        x = g
    while x < b - 1e-9:
        trecho = min(passo, b - x)
        inteiro = trecho >= passo - 1e-6
        pecas.append({
            "offset": round(x, 3),
            "comprimento": round(trecho, 3),
            "tipo": "inteiro" if inteiro else "bolacha",
            "junto_vao": (not inteiro) and b < 1e9,
        })
        x += trecho
    return pecas


def assentar(parede: dict, bloco: tuple[float, float, float],
             vaos: list[dict] | None = None) -> list[dict]:
    """
    Fiada por fiada, com as fiadas interrompidas pelos vãos.

    Amarração: fiada ímpar começa com meio bloco, o que desencontra as juntas
    verticais. Quando existe vão, cada trecho é assentado do seu próprio início,
    e o bloco que encosta no vão é cortado no tamanho que sobra.
    """
    comp_bloco, alt_bloco, _ = bloco
    passo_c = comp_bloco + JUNTA_CM / 100
    passo_h = alt_bloco + JUNTA_CM / 100
    vaos = [v for v in (vaos or [])
            if v["offset"] is not None and v.get("confiavel", True)]

    fiadas = []
    n_fiadas = int(parede["altura"] // passo_h)
    for i in range(n_fiadas):
        z = round(parede["base"] + i * passo_h, 3)
        z_fim = z + passo_h
        # vão interrompe a fiada quando a faixa vertical dele cruza esta fiada
        cortes = [(v["offset"], v["offset"] + v["largura"]) for v in vaos
                  if v["topo"] > z + 1e-6 and v["peitoril"] < z_fim - 1e-6]
        desloc = (comp_bloco / 2) if i % 2 else 0.0

        posicoes = []
        for a, b in _segmentos_livres(parede["comprimento"], cortes):
            posicoes.extend(_assentar_trecho(a, b, desloc, passo_c))

        fiadas.append({
            "fiada": i + 1, "z": z, "blocos": len(posicoes),
            "deslocamento_inicial": round(desloc, 3),
            "vaos_nesta_fiada": len(cortes),
            "meios": sum(1 for p in posicoes if p["tipo"] == "meio"),
            "bolachas": sum(1 for p in posicoes if p["tipo"] == "bolacha"),
            "posicoes": posicoes,
        })
    return fiadas


def vergas(vaos: list[dict], fck: float = 25, phi_mm: float = 10.0,
           gancho: bool = False) -> list[dict]:
    """
    Verga sobre todo vão; contraverga só sob janela (peitoril > 0).

    Comprimento = vão + 2 apoios de 30 cm. Material: canaleta cerâmica
    preenchida com graute e 1 fio de 10 mm, que é o detalhe usual em alvenaria
    de vedação com bloco estrutural.
    """
    ancor = ancoragem(fck, phi_mm, gancho)
    lb = ancor["lb_necessario_m"]
    saida = []
    for v in vaos:
        if v["offset"] is None or not v.get("confiavel", True):
            continue
        apoio = max(APOIO_M, math.ceil(lb * 100 / 5) * 5 / 100)   # 37,7 -> 40 cm
        comp = round(v["largura"] + 2 * apoio, 3)                # canaleta + apoio
        comp_aco = round(v["largura"] + 2 * lb, 3)               # vergalhão + ancoragem
        falta = round(comp - comp_aco, 3)                         # negativo = insuficiente
        pecas = math.ceil(comp / 0.29)
        base = {
            "vao": v["nome"],
            "comprimento": comp,
            "comprimento_armadura": comp_aco,
            "apoio_m": apoio,
            "ancoragem_m": lb,
            "saldo_armadura": falta,
            "alerta": (f"apoio {apoio*100:.0f} cm < ancoragem {lb*100:.1f} cm: "
                       f"usar gancho ou apoio de {math.ceil(lb*100/5)*5:.0f} cm"
                       if falta < 0 else ""),
            "canaletas": pecas,
            "concreto_m3": round(comp * LARG_VERGA * ALT_VERGA * 0.6, 4),
            "aco_kg": round(comp_aco * ACO_VERGA_KG_M, 3),
        }
        saida.append({**base, "tipo": "verga", "z": v["topo"],
                      "inicio": round(v["offset"] - APOIO_M, 3)})
        if v["peitoril"] > 0.01:
            saida.append({**base, "tipo": "contraverga", "z": v["peitoril"],
                          "inicio": round(v["offset"] - APOIO_M, 3)})
    return saida


def plano_completo(caminho_ifc: str) -> dict:
    from ficha import BLOCO_POR_ESPESSURA

    f = ifcopenshell.open(caminho_ifc)
    escala, _ = escala_do_ifc(f)
    paredes = sequenciar(extrair_paredes(caminho_ifc))

    for p in paredes:
        p["vaos"] = _vaos_da_parede(f, p, escala)
        p["alertas"] = []

        # Parede de acabamento (1-3 cm) não entra no plano de assentamento.
        # O Revit modela reboco/revestimento como "parede" de poucos cm; somar
        # bloco nela infla a lista de compra com superfície que não é alvenaria.
        if p.get("acabamento"):
            p["bloco"] = "—"
            p["fiadas"] = []
            p["total_blocos"] = p["total_meios"] = p["total_bolachas"] = 0
            p["total_cortes"] = 0
            p["vergas"] = []
            p["alertas"].append(
                f"parede de {p['espessura'] * 100:.0f} cm: camada de acabamento, "
                f"não alvenaria — área contabilizada, bloco não")
            p.pop("_global_id", None)
            continue

        esp_cm = round(p["espessura"] * 100)
        chave = min(BLOCO_POR_ESPESSURA, key=lambda e: abs(e - esp_cm))
        nome_bloco = BLOCO_POR_ESPESSURA[chave]
        # nome do bloco = largura x altura x comprimento ("14x19x29")
        largura_b, altura_b, comprimento_b = (float(x) / 100 for x in nome_bloco.split("x"))
        p["bloco"] = nome_bloco
        p["fiadas"] = assentar(p, (comprimento_b, altura_b, largura_b), p["vaos"])
        p["total_blocos"] = sum(x["blocos"] for x in p["fiadas"])
        p["total_meios"] = sum(fi["meios"] for fi in p["fiadas"])
        p["total_bolachas"] = sum(fi["bolachas"] for fi in p["fiadas"])
        p["total_cortes"] = p["total_meios"] + p["total_bolachas"]
        p["vergas"] = vergas(p["vaos"])

        # alertas que só aparecem em modelo real
        if p["altura"] > 4.5:
            p["alertas"].append(
                f"altura {p['altura']:.1f} m — parece atravessar pavimentos; "
                f"conferir se a parede é de um andar só")
        if not p["plausivel"]:
            p["alertas"].append("dimensões fora do plausível — medir no modelo")
        mat = (p.get("material") or "").lower()
        if "concret" in mat:
            p["alertas"].append(
                f"material '{p['material']}' não é alvenaria: composição de bloco não se aplica")
        p.pop("_global_id", None)

    todas_vergas = [v for p in paredes for v in p["vergas"]]
    return {
        "arquivo": Path(caminho_ifc).name,
        "unidade": "metros",
        "total_paredes": len(paredes),
        "total_vaos": sum(len(p["vaos"]) for p in paredes),
        "total_vaos_uteis": sum(1 for p in paredes for v in p["vaos"]
                                if v.get("confiavel", True)),
        "total_acabamento_m2": round(sum(p["comprimento"] * p["altura"]
                                         for p in paredes if p.get("acabamento")), 1),
        "total_paredes_acabamento": sum(1 for p in paredes if p.get("acabamento")),
        "total_blocos": sum(p["total_blocos"] for p in paredes),
        "total_cortes": sum(p["total_cortes"] for p in paredes),
        "total_meios": sum(p["total_meios"] for p in paredes),
        "total_bolachas": sum(p["total_bolachas"] for p in paredes),
        "total_vergas": sum(1 for v in todas_vergas if v["tipo"] == "verga"),
        "total_contravergas": sum(1 for v in todas_vergas if v["tipo"] == "contraverga"),
        "total_alertas": sum(len(p.get("alertas", [])) for p in paredes),
        "canaletas": sum(v["canaletas"] for v in todas_vergas),
        "concreto_vergas_m3": round(sum(v["concreto_m3"] for v in todas_vergas), 3),
        "aco_vergas_kg": round(sum(v["aco_kg"] for v in todas_vergas), 2),
        "ancoragem": ancoragem(25, 10.0, False),
        "paredes": paredes,
    }


def salvar(plano: dict, pasta: str | Path) -> dict[str, Path]:
    pasta = Path(pasta)
    pasta.mkdir(exist_ok=True, parents=True)

    j = pasta / "execucao.json"
    j.write_text(json.dumps(plano, ensure_ascii=False, indent=2), encoding="utf-8")

    c = pasta / "assentamento.csv"
    with c.open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh, delimiter=";")
        w.writerow(["sequencia", "parede", "bloco", "fiada", "z_m", "n_blocos",
                    "deslocamento_m", "vaos_na_fiada", "meios", "bolachas"])
        for p in plano["paredes"]:
            for fi in p["fiadas"]:
                w.writerow([p["sequencia"], p["nome"], p["bloco"], fi["fiada"], fi["z"],
                            fi["blocos"], fi["deslocamento_inicial"],
                            fi["vaos_nesta_fiada"], fi["meios"], fi["bolachas"]])

    v = pasta / "vergas.csv"
    with v.open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh, delimiter=";")
        w.writerow(["parede", "tipo", "vao", "inicio_m", "z_m", "comprimento_m",
                    "canaletas", "concreto_m3", "aco_kg"])
        for p in plano["paredes"]:
            for vg in p["vergas"]:
                w.writerow([p["nome"], vg["tipo"], vg["vao"], vg["inicio"], vg["z"],
                            vg["comprimento"], vg["canaletas"], vg["concreto_m3"],
                            vg["aco_kg"]])
    return {"json": j, "csv": c, "vergas": v}


def _fmt_off(v):
    """Offset do vão na parede, ou '?' quando o export não trouxe posição."""
    o = v.get("offset")
    return "?" if o is None else f"{o:.2f}"


if __name__ == "__main__":
    import sys
    alvo = sys.argv[1] if len(sys.argv) > 1 else "casa_vaos.ifc"
    plano = plano_completo(alvo)
    pasta_saida = Path(alvo).parent / "execucao"
    salvar(plano, pasta_saida)

    print(f"paredes {plano['total_paredes']} | vãos {plano['total_vaos']} | "
          f"blocos {plano['total_blocos']} | meios {plano['total_meios']} | "
          f"bolachas {plano['total_bolachas']}")
    print(f"vergas {plano['total_vergas']} | contravergas {plano['total_contravergas']} | "
          f"canaletas {plano['canaletas']} | concreto {plano['concreto_vergas_m3']} m3 | "
          f"aço {plano['aco_vergas_kg']} kg")
    print()
    for p in plano["paredes"]:
        print(f"{p['sequencia']}. {p['nome']} — {p['comprimento']:.2f} m · "
              f"bloco {p['bloco']} · {p['total_blocos']} blocos")
        for v in p["vaos"]:
            print(f"     vão: {v['nome']:<16} larg {v['largura']:.2f} · "
                  f"peitoril {v['peitoril']:.2f} · topo {v['topo']:.2f} · "
                  f"offset {_fmt_off(v)}")
        for vg in p["vergas"]:
            print(f"     {vg['tipo']:<12} {vg['vao']:<16} canaleta {vg['comprimento']:.2f} m · "
                  f"armadura {vg['comprimento_armadura']:.2f} m · z {vg['z']:.2f} · "
                  f"{vg['canaletas']} canaletas · {vg['aco_kg']:.2f} kg")
            if vg["alerta"]:
                print(f"        ATENÇÃO: {vg['alerta']}")
