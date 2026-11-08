"""
extrator.py — Lê um arquivo IFC e devolve os quantitativos em JSON.

Por que IFC: é o único formato aberto que Revit, ArchiCAD, Tekla e Civil3D
exportam. Com ele você lê o modelo do cliente sem precisar de licença deles
nem de Revit instalado. A biblioteca é o ifcopenshell.

Regra de ouro: preferir SEMPRE a quantidade declarada no arquivo (Qto_*),
porque foi o software do cliente que mediu. Só calcular pela geometria quando
ela não existir — e nesse caso marcar como estimativa, para o orçamento não
mentir com cara de precisão.

Uso:
    python extrator.py modelo.ifc            # imprime o relatório
    python extrator.py modelo.ifc --json     # devolve JSON puro
"""
from __future__ import annotations

import json
import sys
from collections import defaultdict
from typing import Optional

import ifcopenshell
import ifcopenshell.util.element as ue

# tipo IFC -> (unidade de medida, quantidade procurada nos conjuntos Qto_*)
REGRAS = {
    "IfcWall":        ("m3", "NetVolume"),
    "IfcWallStandardCase": ("m3", "NetVolume"),
    "IfcSlab":        ("m3", "NetVolume"),
    "IfcColumn":      ("m3", "NetVolume"),
    "IfcBeam":        ("m3", "NetVolume"),
    "IfcFooting":     ("m3", "NetVolume"),
    "IfcRoof":        ("m2", "GrossArea"),
    "IfcDoor":        ("un", None),
    "IfcWindow":      ("un", None),
    "IfcStair":       ("un", None),
}

# quantidades secundárias que interessam ao orçamento de forma
SECUNDARIAS = {
    "IfcWall": [("m2", "NetSideArea")],
    "IfcSlab": [("m2", "GrossArea")],
    "IfcColumn": [("m2", "OuterSurfaceArea")],
    "IfcBeam": [("m2", "OuterSurfaceArea")],
}


def _qto(elemento) -> dict[str, float]:
    """Junta todos os conjuntos de quantidades declarados no elemento."""
    achados: dict[str, float] = {}
    for pset in (ue.get_psets(elemento) or {}).values():
        for chave, valor in (pset or {}).items():
            if isinstance(valor, (int, float)) and not isinstance(valor, bool):
                achados.setdefault(chave, float(valor))
    return achados


def extrair(caminho: str) -> dict:
    modelo = ifcopenshell.open(caminho)
    projeto = modelo.by_type("IfcProject")
    nome = projeto[0].Name if projeto else "sem nome"

    itens: list[dict] = []
    resumo: dict[str, dict] = defaultdict(lambda: {"quantidade": 0.0, "unidade": "", "declarado": True})

    for tipo, (unidade, chave) in REGRAS.items():
        for el in modelo.by_type(tipo):
            qtos = _qto(el)
            if chave is None:                       # portas, janelas, escadas: contagem
                qtd = 1.0
                declarado = True
            else:
                qtd = qtos.get(chave)
                declarado = qtd is not None
                if qtd is None:                      # sem Qto_*: tenta irmãos de nome parecido
                    for k, v in qtos.items():
                        if k.lower().endswith(chave.lower().replace("net", "")):
                            qtd = v
                            break
                if qtd is None:
                    qtd = 0.0

            item = {
                "tipo": tipo,
                "nome": el.Name or "",
                "global_id": el.GlobalId,
                "unidade": unidade,
                "quantidade": round(qtd, 4),
                "declarado": declarado,
                "secundarias": [],
            }
            for un2, chave2 in SECUNDARIAS.get(tipo, []):
                v2 = qtos.get(chave2)
                if v2 is not None:
                    item["secundarias"].append(
                        {"unidade": un2, "quantidade": round(float(v2), 4), "chave": chave2})
            itens.append(item)

            r = resumo[tipo]
            r["quantidade"] += qtd
            r["unidade"] = unidade
            r["declarado"] = r["declarado"] and declarado

    for tipo, r in resumo.items():
        r["quantidade"] = round(r["quantidade"], 4)

    andares = [s.Name or f"nível {s.GlobalId[:4]}" for s in modelo.by_type("IfcBuildingStorey")]
    return {
        "arquivo": caminho.split("\\")[-1].split("/")[-1],
        "obra": nome,
        "schema": modelo.schema,
        "andares": andares,
        "resumo": dict(resumo),
        "itens": itens,
        "sem_declaracao": [i["tipo"] for i in itens if not i["declarado"] and i["tipo"] not in ("IfcDoor", "IfcWindow", "IfcStair")],
    }


def relatorio(dados: dict) -> str:
    linhas = [f"obra: {dados['obra']}   |   schema: {dados['schema']}",
              f"andares: {', '.join(dados['andares']) or '-'}", ""]
    linhas.append(f"{'tipo IFC':<24}{'quantidade':>12}{'un':>4}  declarado")
    linhas.append("-" * 56)
    for tipo, r in sorted(dados["resumo"].items(), key=lambda x: -x[1]["quantidade"]):
        linhas.append(f"{tipo:<24}{r['quantidade']:>12.2f}{r['unidade']:>4}  "
                      f"{'sim' if r['declarado'] else 'NÃO (estimado)'}")
    if dados["sem_declaracao"]:
        linhas.append("")
        linhas.append("atenção: elementos sem quantidade declarada no IFC — "
                      "o orçamento precisa de medição no modelo")
        linhas += [f"  - {t}" for t in sorted(set(dados["sem_declaracao"]))]
    return "\n".join(linhas)


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("uso: python extrator.py modelo.ifc [--json]")
        raise SystemExit(1)
    dados = extrair(sys.argv[1])
    if "--json" in sys.argv:
        print(json.dumps(dados, ensure_ascii=False, indent=2))
    else:
        print(relatorio(dados))
