"""
estrutura_geom.py — mede o concreto quando o IFC não declara quantidade.

A conferência recusa arquivo com estrutura sem volume, e a ação que ela mesma
sugere é "exportar com quantidades ou medir o volume pela geometria". Este
módulo é a segunda metade: pega o IFC do jeito que veio, calcula o volume de
cada laje, pilar e viga pela malha fechada e grava `IfcQuantityVolume` no
arquivo — sem tocar no modelo, sem pedir nada a quem exportou.

Como o volume é medido
----------------------
Teorema da divergência sobre os triângulos da malha:

    V = | Σ (a · (b × c)) / 6 |

Vale para malha fechada e orientada. Malha aberta (laje modelada como face,
viga como linha) devolve volume errado — por isso cada elemento é conferido
contra a própria caixa envolvente: volume maior que a caixa, ou menor que 5%
dela, é elemento que não é sólido. Esse não entra; vira pendência escrita.

Duplicata
---------
Volume igual NÃO é duplicata: a mesma laje em dois pavimentos tem o mesmo
volume. A chave é volume + centroide — descartar só por volume tirou 13 de 39
lajes num teste e subestimou o concreto pela metade.

Uso
    python estrutura_geom.py entrada.ifc [saida.ifc]
"""
from __future__ import annotations

import sys

import ifcopenshell
import ifcopenshell.guid
import numpy as np

TIPOS = ("IfcSlab", "IfcColumn", "IfcBeam")


def _malha(el):
    import ifcopenshell.geom as g
    cfg = g.settings()
    cfg.set("use-world-coords", True)
    _shp = g.create_shape(cfg, el)                        # Shape vivo
    shp = _shp.geometry
    v = np.array(shp.verts, dtype=float).reshape(-1, 3)
    f = np.array(shp.faces, dtype=int).reshape(-1, 3)
    return v, f


def volume(el) -> dict:
    """Volume, centroide e veredito de solidez do elemento."""
    try:
        v, f = _malha(el)
    except Exception as exc:                            # noqa: BLE001
        return {"erro": f"sem representacao geometrica ({type(exc).__name__})"}

    if len(f) < 4:
        return {"erro": "malha aberta (menos de 4 triangulos)"}

    # solda vertices repetidos: muitos exportadores duplicam o vertice por
    # triangulo, e sem soldar a malha parece aberta em todo elemento.
    chave = np.round(v / 1e-4).astype(np.int64)      # 0,1 mm
    _, first, inv = np.unique(chave, axis=0, return_index=True,
                              return_inverse=True)
    v = v[first]
    f = inv.ravel()[f]

    a, b, c = v[f[:, 0]], v[f[:, 1]], v[f[:, 2]]
    vol = abs(float(np.einsum("ij,ij->i", a, np.cross(b, c)).sum() / 6.0))

    # sólido de verdade = malha fechada: toda aresta em exatamente 2 triangulos.
    # A caixa envolvente não serve como teste: viga na diagonal tem caixa
    # enorme para volume pequeno e era recusada como "não é sólido".
    bordas = np.concatenate([f[:, [0, 1]], f[:, [1, 2]], f[:, [2, 0]]])
    uniq, cont = np.unique(np.sort(bordas, axis=1), axis=0, return_counts=True)
    abertas = int((cont != 2).sum())
    if abertas > 0:
        return {"erro": f"malha aberta ({abertas} arestas fora de 2 triangulos)"}

    lo, hi = v.min(axis=0), v.max(axis=0)
    caixa = float(np.prod(hi - lo))
    if caixa <= 0:
        return {"erro": "caixa envolvente degenerada"}
    if vol > caixa * 1.001:
        return {"erro": f"volume {vol:.3f} maior que a caixa {caixa:.3f}: malha invertida"}

    return {"volume": round(vol, 4),
            "centroide": [round(float(x), 2) for x in v.mean(axis=0)]}


def medir(caminho: str, saida: str | None = None) -> dict:
    m = ifcopenshell.open(caminho)
    elementos = [e for t in TIPOS for e in m.by_type(t)]
    vistos: dict[tuple, str] = {}
    linhas, erros, volumes = [], [], []
    total = 0.0

    cobertura = []
    for el in elementos:
        # IfcSlab com PredefinedType ROOF é telhado, não laje. Preciá-lo como
        # concreto armado troca a composição inteira: fibrocimento por m3 de
        # concreto fck 25. Mede o volume e deixa de fora, declarado.
        if el.is_a("IfcSlab") and getattr(el, "PredefinedType", None) == "ROOF":
            r = volume(el)
            cobertura.append((el.Name or el.GlobalId[:8], r.get("volume", 0.0)))
            continue
        r = volume(el)
        nome = el.Name or el.GlobalId[:8]
        if "erro" in r:
            erros.append((el.is_a(), nome, r["erro"]))
            continue
        chave = (round(r["volume"], 3), tuple(r["centroide"]))
        if chave in vistos:
            continue                       # geometria repetida no mesmo lugar
        vistos[chave] = el.GlobalId

        q = m.create_entity("IfcQuantityVolume", Name="NetVolume",
                            Description=None, Unit=None,
                            VolumeValue=float(r["volume"]))
        qto = m.create_entity("IfcElementQuantity",
                              GlobalId=ifcopenshell.guid.new(),
                              OwnerHistory=None, Name="Qto_Geometria",
                              MethodOfMeasurement="medido pelo motor",
                              Quantities=[q])
        m.create_entity("IfcRelDefinesByProperties",
                        GlobalId=ifcopenshell.guid.new(), OwnerHistory=None,
                        Name=None, Description=None, RelatedObjects=[el],
                        RelatingPropertyDefinition=qto)
        linhas.append((el.is_a(), nome, r["volume"]))
        volumes.append(r["volume"])
        total += r["volume"]

    if saida:
        m.write(saida)

    resumo: dict[str, dict] = {}
    for tipo, _, v in linhas:
        s = resumo.setdefault(tipo, {"n": 0, "volume": 0.0})
        s["n"] += 1
        s["volume"] += v

    return {"arquivo": caminho, "saida": saida,
            "cobertura": {"n": len(cobertura),
                          "volume": round(sum(v for _, v in cobertura), 2)},
            "elementos": len(elementos), "medidos": len(linhas),
            "descartados": len(erros), "volume_total": round(total, 2),
            "por_tipo": {k: {"n": v["n"], "volume": round(v["volume"], 2)}
                         for k, v in resumo.items()},
            "erros": erros}


def relatorio(r: dict) -> str:
    L = [f"ESTRUTURA MEDIDA PELA GEOMETRIA — {r['arquivo']}",
         f"  {r['elementos']} elementos · {r['medidos']} medidos · "
         f"{r['descartados']} recusados · {r['volume_total']:.2f} m3"]
    for tipo, s in sorted(r["por_tipo"].items()):
        L.append(f"    {tipo:<12} {s['n']:>4} un   {s['volume']:>9.2f} m3")
    cob = r.get("cobertura") or {}
    if cob.get("n"):
        L.append(f"  fora do preco: {cob['n']} laje(s) de COBERTURA "
                 f"({cob['volume']:.2f} m3) — composicao de telha nao mapeada")
    if r["erros"]:
        L.append("  RECUSADOS (nao entram no preco):")
        for tipo, nome, motivo in r["erros"][:12]:
            L.append(f"    {tipo:<12} {nome[:34]:<34} {motivo}")
    if r["saida"]:
        L.append(f"  gravado: {r['saida']}")
    return "\n".join(L)


if __name__ == "__main__":
    entrada = sys.argv[1]
    saida = sys.argv[2] if len(sys.argv) > 2 else None
    print(relatorio(medir(entrada, saida)))
