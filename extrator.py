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

import unidades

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


def _area_declarada(qtos: dict) -> float | None:
    """Maior área declarada. Não decide nada sozinha — ver _candidatos_de_volume."""
    vals = [float(qtos[k]) for k in CHAVES_AREA if qtos.get(k)]
    return max(vals) if vals else None


# Nenhum elemento de edificação tem espessura fora desta faixa. É o que separa
# "volume em outra unidade" de "volume simplesmente errado".
FAIXA_ESPESSURA = (0.02, 2.0)          # metros — laje, parede, sapata
FAIXA_SECAO = (0.001, 5.0)             # m² — pilar e viga: volume / comprimento


def _espessura_implicita(qtd: float, area: float) -> float:
    return qtd / area if area else 0.0


CHAVES_AREA = ("GrossArea", "NetArea", "GrossSideArea", "NetSideArea",
               "OuterSurfaceArea", "CrossSectionArea")


def _candidatos_de_volume(qtos: dict, escala: float):
    """Réguas possíveis para o volume declarado, cada uma com sua faixa física.

    Não decide pelo tipo de entidade nem pela primeira área que aparece: uma
    estaca de aço vem modelada como IfcSlab, com GrossArea sendo a seção
    (0,0707 m²) e NetArea a superfície lateral (5,80 m²). Escolher a primeira
    dava "6 m de espessura" e bloqueava o modelo inteiro. Qualquer área que
    faça volume / área cair numa espessura plausível serve como régua.
    """
    cands = [(float(qtos[k]), FAIXA_ESPESSURA) for k in CHAVES_AREA if qtos.get(k)]
    comp = qtos.get("Length")
    if comp:
        cands.append((float(comp) * escala, FAIXA_SECAO))
    return cands


def _coerir_volume(qtd: float, qtos: dict, tipo: str = "",
                   escala: float = 1.0) -> tuple[float, float]:
    """Devolve o volume em m³ e o fator aplicado.

    O volume declarado não traz unidade: o IFC declara a unidade de comprimento
    e a de área, nunca a de volume. O Revit grava o volume em LITROS mesmo com
    o comprimento em mm, então uma laje de 146,199 m² declara 68713,5564 em vez
    de 68,7136. Lido como m³, isso vira R$ 165 milhões numa casa de 5 paredes,
    com veredito verde.

    A conferência não é heurística e não depende de espessura declarada (o
    campo Width de uma laje é a largura em planta, não a espessura). Testa as
    réguas que o arquivo oferece — volume / área de face = espessura,
    volume / comprimento = seção — e só aceita a potência de dez que faz algum
    quociente cair na faixa física. Erro de 3x não é erro de unidade e fica
    como está.

    `tipo` fica na assinatura por compatibilidade; a decisão é numérica.
    """
    cands = _candidatos_de_volume(qtos, escala)
    if not (cands and qtd):
        return qtd, 1.0
    for ref, (lo, hi) in cands:
        if lo <= qtd / ref <= hi:
            return qtd, 1.0
    # Só para baixo. O erro observado é sempre volume declarado MAIOR do que é:
    # litros (÷1e3) e mm³ (÷1e9) num arquivo com comprimento em mm. Dividir por
    # mil um volume que já estava certo inventa um número — 112 vigas leves de
    # 1,03 m³ viravam 1.029 m³ e o modelo inflava 95%.
    for f in (1e-3, 1e-6, 1e-9):
        for ref, (lo, hi) in cands:
            if lo <= qtd * f / ref <= hi:
                return qtd * f, f
    return qtd, 1.0


def _normalizar_qtos(qtos: dict, escala_area: float, escala_volume: float) -> None:
    """Leva as quantidades declaradas para m² e m³ na própria origem.

    O IFC declara a unidade de área e a de volume separadamente da de
    comprimento. Converter aqui, uma vez, é o que impede o resto do motor de
    tratar milímetro quadrado como metro quadrado.
    """
    if escala_area != 1.0:
        for k in CHAVES_AREA:
            if qtos.get(k):
                qtos[k] = qtos[k] * escala_area
    if escala_volume != 1.0:
        for k in ("NetVolume", "GrossVolume"):
            if qtos.get(k):
                qtos[k] = qtos[k] * escala_volume


def extrair(caminho: str) -> dict:
    modelo = ifcopenshell.open(caminho)
    projeto = modelo.by_type("IfcProject")
    nome = projeto[0].Name if projeto else "sem nome"
    u = unidades.unidades_do_ifc(modelo)
    escala = u["comprimento"]
    # None = o arquivo não declara a unidade; 1,0 e a conferência física decide.
    escala_area = u["area"] or 1.0
    escala_volume = u["volume"] or 1.0

    itens: list[dict] = []
    resumo: dict[str, dict] = defaultdict(lambda: {"quantidade": 0.0, "unidade": "", "declarado": True})

    for tipo, (unidade, chave) in REGRAS.items():
        for el in modelo.by_type(tipo):
            qtos = _qto(el)
            _normalizar_qtos(qtos, escala_area, escala_volume)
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

            fator = 1.0
            if unidade == "m3" and qtd:
                # volume declarado chega sem unidade: confere contra área ×
                # espessura declaradas antes de entrar no orçamento
                qtd, fator = _coerir_volume(qtd, qtos, tipo, escala)

            item = {
                "tipo": tipo,
                "nome": el.Name or "",
                "global_id": el.GlobalId,
                "unidade": unidade,
                "quantidade": round(qtd, 4),
                "declarado": declarado,
                "conversao": fator if fator != 1.0 else None,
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
