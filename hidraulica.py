"""
hidraulica.py — quantitativo de tubulacao a partir do IFC.

O motor de alvenaria/estrutura nao precifica instalacao — e nao deve fingir
que precifica. Este modulo faz a parte que da para fazer sem inventar preco:
mede o que existe e entrega em metro por diametro e em numero de pecas, pronto
para pedir cotacao ao fornecedor.

Regras (as mesmas do resto do motor):

1. Diametro NAO se lê do atributo sem conferir. Em engenhaBIM-HIDRO-001.ifc o
   InnerDiameter declarado e ~30x o diametro real: 3/4" aparece como 609,6 mm.
   Se o preco fosse por atributo, tubo de 20 mm seria comprado como tubo de 24".
   O diametro sai da GEOMETRIA (menor dimensao da secao) e o atributo so entra
   se concordar com ela.
2. Comprimento de trecho inclinado nao e a maior dimensao da caixa: e
   sqrt(dx^2 + dy^2 + dz^2 - d^2), que desconta o diametro embutido na caixa.
3. Falta de dado vira PENDENTE. Nao ha preco de tubo aqui: o modulo entrega
   quantidade e diz que o preco e do fornecedor.

Uso:
    python hidraulica.py arquivo.ifc [--json]
"""

from __future__ import annotations

import json
import math
import sys
from collections import Counter, defaultdict

import ifcopenshell
import ifcopenshell.geom
import ifcopenshell.util.element as ue


# Diametro externo comercial de PVC (mm) -> nome comercial.
# A geometria medida tem ruido de 1-3 mm, entao a classificacao usa a menor
# distancia, nao igualdade.
COMERCIAIS = [
    (20, '20 mm (3/4")'), (25, '25 mm (1")'), (32, '32 mm (1.1/4")'),
    (40, '40 mm (1.1/2")'), (50, '50 mm (2")'), (60, '60 mm (2.1/2")'),
    (75, '75 mm (3")'), (85, '85 mm (3.1/2")'), (100, '100 mm (4")'),
    (150, '150 mm (6")'), (200, '200 mm (8")'), (250, '250 mm (10")'),
    (300, '300 mm (12")'),
]


def _comercial(mm: float) -> str:
    if not mm:
        return "?"
    alvo = min(COMERCIAIS, key=lambda c: abs(c[0] - mm))
    return alvo[1]


def _declarado(el) -> float | None:
    """Diametro declarado, em mm, so para conferencia — nunca como verdade."""
    for ps in ue.get_psets(el).values():
        for chave in ("InnerDiameter", "NominalDiameter"):
            v = ps.get(chave)
            if v is None:
                continue
            if isinstance(v, (int, float)):
                return float(v)
            txt = str(v).replace(",", ".").replace("ø", "").replace('"', "").strip()
            if "/" in txt:                      # 3/4, 1.1/2
                partes = txt.split()
                if len(partes) == 2:            # 1 1/2
                    inteiro, frac = partes
                elif "x" in txt.lower():
                    continue
                else:
                    inteiro, frac = "0", txt
                try:
                    n, d = frac.split("/")
                    return (float(inteiro) + float(n) / float(d)) * 25.4
                except ValueError:
                    return None
            try:
                return float(txt) * 25.4 if "." in txt and float(txt) < 20 else float(txt)
            except ValueError:
                return None
    return None


def _medidas(el, settings) -> tuple[float, float]:
    """(comprimento_m, diametro_mm) pela geometria, por SVD no eixo do tubo.

    A caixa envolvente nao serve para diametro: num tubo inclinado em XZ as
    tres dimensoes ficam parecidas (todas ~L/raiz(2)) e a "segunda menor"
    dimensao vira comprimento — foi assim que 3" virou 6". O eixo principal
    do cilindro (SVD) separa comprimento de secao: projeta-se os vertices no
    eixo, o comprimento e a amplitude da projecao e o raio e a distancia
    media dos vertices da ponta ate o eixo.
    """
    import numpy as np
    _shp = ifcopenshell.geom.create_shape(settings, el)    # Shape vivo
    v = np.array(_shp.geometry.verts, dtype=float).reshape(-1, 3)
    c = v - v.mean(0)
    # eixo = direcao de maior variancia
    _, _, vt = np.linalg.svd(c, full_matrices=False)
    eixo = vt[0]
    t = c @ eixo
    L = float(t.max() - t.min())
    ponta = c[t <= np.median(t)]
    perp = ponta - np.outer(ponta @ eixo, eixo)
    r = float(np.linalg.norm(perp, axis=1).mean()) if len(perp) else 0.0
    return L, 2 * r * 1000.0


def _tipos(m, *nomes) -> list:
    """
    by_type tolerante ao schema.

    IFC2X3 nao tem IfcPipeSegment nem IfcPipeFitting: by_type levanta
    RuntimeError e o modulo inteiro morria antes de medir qualquer trecho —
    modelo 2X3 nunca era medido, e o usuario recebia uma excecao em vez de
    "0 trechos" com a pendencia escrita.
    """
    achados = []
    for nome in nomes:
        try:
            achados.extend(m.by_type(nome))
        except RuntimeError:          # entidade nao existe neste schema
            continue
    return achados


def medir(caminho: str) -> dict:
    m = ifcopenshell.open(caminho)
    st = ifcopenshell.geom.settings()
    st.set("use-world-coords", True)

    por_dn: dict[str, list] = defaultdict(lambda: [0, 0.0])   # [trechos, metros]
    declarados: list[float] = []
    medidos: list[float] = []
    sem_medida: list[str] = []

    for s in _tipos(m, "IfcPipeSegment", "IfcFlowSegment"):
        try:
            L, d_mm = _medidas(s, st)
            if L <= 0.01 or L > 300 or d_mm <= 2 or d_mm > 2000:
                raise ValueError("medida implausivel")
        except Exception:
            sem_medida.append(s.GlobalId)
            continue
        nome = _comercial(d_mm)
        por_dn[nome][0] += 1
        por_dn[nome][1] += L
        dc = _declarado(s)
        if dc:
            declarados.append(dc)
            medidos.append(d_mm)

    # confianca do atributo: razao declarado/medido
    razao = None
    if declarados:
        import statistics
        razao = statistics.median(d / q for d, q in zip(declarados, medidos) if q > 1)
    atributo_confiavel = bool(razao and 0.8 <= razao <= 1.25)

    pecas = {}
    # IfcSanitaryTerminal e IfcWasteTerminal sao subtipos de IfcFlowTerminal:
    # listar os tres separado conta o mesmo aparelho mais de uma vez.
    for tipo, rotulo in (("IfcPipeFitting", "conexoes"),
                         ("IfcValve", "registros/valvulas"),
                         ("IfcFlowTerminal", "aparelhos (vaso, lavatorio, tanque, ralo)"),
                         ("IfcTank", "reservatorios")):
        n = len(_tipos(m, tipo))
        if n:
            pecas[rotulo] = n

    total_m = sum(v[1] for v in por_dn.values())
    total_trechos = sum(v[0] for v in por_dn.values())

    pendencias = [
        "preco do tubo e das conexoes: o motor nao tem composicao de instalacao "
        "hidrossanitaria — cotar com o fornecedor por diametro e por peca",
    ]
    if sem_medida:
        pendencias.append(
            f"{len(sem_medida)} trecho(s) sem medida confiavel: {', '.join(sem_medida[:5])}")
    if declarados and not atributo_confiavel:
        pendencias.append(
            f"o diametro declarado no arquivo nao serve ({razao:.1f}x o medido): "
            "usar a medicao da geometria, nunca o atributo")

    return {
        "arquivo": caminho,
        "trechos": total_trechos,
        "metros": round(total_m, 1),
        "por_diametro": {k: {"trechos": v[0], "metros": round(v[1], 1)}
                         for k, v in sorted(por_dn.items(),
                                            key=lambda kv: -kv[1][1])},
        "pecas": pecas,
        "diametro_declarado": {
            "razao_declarado_medido": round(razao, 2) if razao else None,
            "confiavel": atributo_confiavel,
            "amostras": len(declarados),
        },
        "sem_medida": len(sem_medida),
        "pendencias": pendencias,
    }


def relatorio(r: dict) -> str:
    L = [f"QUANTITATIVO HIDROSSANITARIO  {r['arquivo']}", "=" * 74,
         f"  {r['metros']} m em {r['trechos']} trechos", ""]
    L.append("  diametro            trechos      metros")
    for dn, v in r["por_diametro"].items():
        L.append(f"  {dn:<20}{v['trechos']:>7}{v['metros']:>12.1f}")
    L.append("")
    if r["pecas"]:
        L.append("  pecas:")
        for k, n in r["pecas"].items():
            L.append(f"    {k:<24}{n:>5}")
        L.append("")
    d = r["diametro_declarado"]
    if d["amostras"]:
        estado = "confere" if d["confiavel"] else "NAO CONFERE — usar a geometria"
        L.append(f"  diametro declarado no arquivo: {d['razao_declarado_medido']}x "
                 f"o medido ({estado})")
    if r["pendencias"]:
        L.append("")
        for p in r["pendencias"]:
            L.append(f"  PENDENTE  {p}")
    return "\n".join(L)


if __name__ == "__main__":
    if len(sys.argv) < 2:
        raise SystemExit("uso: python hidraulica.py arquivo.ifc [--json]")
    res = medir(sys.argv[1])
    if "--json" in sys.argv:
        print(json.dumps(res, ensure_ascii=False, indent=2, default=str))
    else:
        print(relatorio(res))
