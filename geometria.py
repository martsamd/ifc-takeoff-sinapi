"""
geometria.py — Mede a parede pelo eixo dela, não pela caixa envolvente.

Por que existe: a caixa envolvente (bounding box) serve para parede alinhada aos
eixos. Numa parede diagonal — comum em planta com ângulo, sacada, escada — a
caixa mede o retângulo que contém a parede, e a "espessura" sai como o vão da
diagonal. No modelo real de teste, uma parede de 15 cm apareceu com 3,98 m.

Aqui a direção da parede vem da componente principal dos vértices (SVD):
  - projeta-se os pontos no eixo principal  -> comprimento
  - no eixo perpendicular                    -> espessura
Funciona para qualquer ângulo, e devolve também o ângulo para classificar
horizontal, vertical ou oblíqua.

UNIDADE — o ponto onde é fácil errar 1000x
------------------------------------------
O ifcopenshell costuma devolver a geometria JÁ em metros, mesmo quando o
arquivo declara milímetro: school_str.ifc declara MILLIMETRE, tem coordenadas
cruas até 56.522 e sai com 36,1 m no eixo. Mas isso não é garantido — um IFC4
gerado aqui no projeto declarava MILLIMETRE e devolvia 5.000 para uma parede de
5 m. Confiar só na declaração erra num caso; confiar só na geometria erra no
outro.

Então a regra é: mede como se fosse metro e, se a MEDIDA for fisicamente
impossível, aplica a escala do arquivo. Parede com mais de 2 m de espessura,
vão com mais de 20 m de largura: é unidade trocada, não é projeto.
"""
from __future__ import annotations

import math

import ifcopenshell
import ifcopenshell.geom
import numpy as np

LIMITE_ESPESSURA_M = 2.0     # parede mais grossa que isso não existe
LIMITE_VAO_M = 20.0          # vão mais largo que isso não existe


def _medir_retangulo(v: np.ndarray) -> dict:
    """Mede o retângulo de uma parede a partir dos vértices já em metros."""
    pts = v[:, :2]
    if len(pts) < 3:
        return {}

    z = v[:, 2]
    altura = float(z.max() - z.min())
    base = float(z.min())

    centro = pts.mean(axis=0)
    _, _, vt = np.linalg.svd(pts - centro, full_matrices=False)
    direcao = vt[0]
    perp = np.array([-direcao[1], direcao[0]])

    t = (pts - centro) @ direcao
    d = (pts - centro) @ perp
    comprimento = float(t.max() - t.min())
    espessura = float(d.max() - d.min())

    ini = centro + direcao * t.min()
    fim = centro + direcao * t.max()
    angulo = math.degrees(math.atan2(direcao[1], direcao[0])) % 180

    if angulo < 5 or angulo > 175:
        eixo = "X"
    elif 85 < angulo < 95:
        eixo = "Y"
    else:
        eixo = "obliqua"

    return {
        "comprimento": round(comprimento, 3),
        "espessura": round(espessura, 3),
        "altura": round(altura, 3),
        "base": round(base, 3),
        "inicio": [round(float(ini[0]), 3), round(float(ini[1]), 3)],
        "fim": [round(float(fim[0]), 3), round(float(fim[1]), 3)],
        "angulo": round(angulo, 1),
        "eixo": eixo,
        "plausivel": comprimento > 0.3 and 0.02 < espessura < 0.60,
    }


def retangulo_da_parede(vertices: np.ndarray, escala: float = 1.0) -> dict:
    """
    vertices: array (n, 3), na unidade que o ifcopenshell devolveu.
    escala: fator para metro vindo de unidades.escala_do_ifc (0,001 para mm).

    Devolve comprimento, espessura, altura, início, fim, ângulo e eixo — em
    metros, sempre.
    """
    v = np.asarray(vertices, dtype=float)
    med = _medir_retangulo(v)
    if not med:
        return {}

    # já em metros? então a espessura é plausível. não é? aplica a escala.
    if escala != 1.0 and med["espessura"] > LIMITE_ESPESSURA_M:
        alternativo = _medir_retangulo(v * escala)
        if alternativo and alternativo["espessura"] <= LIMITE_ESPESSURA_M:
            return alternativo
    return med


def sobreposicao_vao(vertices_vao: np.ndarray, med: dict) -> float | None:
    """Área do vão que cai DENTRO do retângulo da parede, em m².

    Devolve None quando não dá para calcular (sem retângulo da parede, geometria
    insuficiente) e 0,0 quando calculou e não há sobreposição. A diferença
    importa: zero é resposta — o vazio não é desta parede — e tratá-lo como
    "não sei" faz o vão inteiro ser deduzido em todas as paredes que ele toca.

    Por que não basta largura × altura do vão: o mesmo IfcOpeningElement pode
    atravessar vários elementos, e o export vincula o vazio inteiro a cada um.
    No Ifc4_Revit_ARC uma parede de 4,541 × 2,70 m recebe vão de 12,446 × 3,90 m
    que só encosta na esquina dela; as aberturas que de fato cabem somam 6,27 m²
    e o autor declara 6,35 m² deduzidos. Só a interseção dá esse número.
    """
    if not med or vertices_vao is None:
        return None
    v = np.asarray(vertices_vao, dtype=float)
    if v.ndim != 2 or len(v) < 4:
        return None
    if not all(k in med for k in ("inicio", "fim", "base", "altura")):
        return None
    p0 = np.asarray(med["inicio"], dtype=float)
    p1 = np.asarray(med["fim"], dtype=float)
    d = p1 - p0
    comprimento = float(np.linalg.norm(d))
    if comprimento <= 0:
        return None
    u = d / comprimento

    t = (v[:, :2] - p0) @ u
    z0, altura = float(med["base"]), float(med["altura"])
    z = v[:, 2]

    ao_longo = max(0.0, min(float(t.max()), comprimento) - max(float(t.min()), 0.0))
    na_vertical = max(0.0, min(float(z.max()), z0 + altura) - max(float(z.min()), z0))
    return round(ao_longo * na_vertical, 4)


def medidas_do_elemento(elemento, escala: float = 1.0) -> tuple[float, float] | None:
    """
    Largura e altura de um vão, em METROS, em três tentativas — da mais barata
    à mais cara:

      1. atributo do próprio elemento (IfcDoor/IfcWindow têm OverallWidth/Height)
      2. quantidades do elemento (Qto_OpeningBaseQuantities)
      3. geometria em coordenadas de mundo

    Só a geometria já vem em metros; atributo e quantidade vêm na unidade do
    arquivo e por isso levam a escala.

    Mora aqui, e não em execucao.py, porque é MEDIÇÃO: quem orça e quem faz o
    plano de fiadas precisam do mesmo número, e enquanto esta função viveu no
    módulo de execução, ficha.py importava execucao.py e execucao.py importava
    ficha.py — ciclo escondido dentro de funções. Foi essa junta que deixou
    passar a escala ausente: vão em mm² em modelo de milímetro, parede saindo do
    orçamento sem aviso.
    """
    larg = getattr(elemento, "OverallWidth", None)
    alt = getattr(elemento, "OverallHeight", None)

    if not (larg and alt):
        for rel in getattr(elemento, "IsDefinedBy", []) or []:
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

    v = vertices_mundo(elemento)
    if v is None:
        return None
    return medidas_da_abertura(v, escala)


def vertices_mundo(elemento) -> np.ndarray | None:
    """Vértices da geometria em coordenadas de mundo, já em metros."""
    cfg = ifcopenshell.geom.settings()
    cfg.set("use-world-coords", True)
    try:
        shp = ifcopenshell.geom.create_shape(cfg, elemento)
    except Exception:                              # noqa: BLE001
        return None
    v = np.array(shp.geometry.verts, dtype=float)
    return v.reshape(-1, 3) if v.size else None


def medidas_da_abertura(vertices: np.ndarray, escala: float = 1.0) -> tuple[float, float] | None:
    """
    Largura e altura de um vão, em METROS.

    Largura = maior dimensão horizontal; a menor é a espessura da parede que o
    vão atravessa. Altura = diferença em Z.

    Existe porque vão só por atributo/Qto não basta: a CoordinationView do
    Revit não exporta nenhuma IfcQuantity, e num modelo real de 49 aberturas o
    plano lia zero — parede inteira, orçamento fechando sem parecer que faltou.
    """
    v = np.asarray(vertices, dtype=float)
    if v.ndim != 2 or len(v) < 4:
        return None

    def medir(a: np.ndarray) -> tuple[float, float] | None:
        dx = float(a[:, 0].max() - a[:, 0].min())
        dy = float(a[:, 1].max() - a[:, 1].min())
        dz = float(a[:, 2].max() - a[:, 2].min())
        largura = max(dx, dy)
        if largura <= 0.05 or dz <= 0.05:
            return None
        return round(largura, 3), round(dz, 3)

    medida = medir(v)
    if medida and escala != 1.0 and medida[0] > LIMITE_VAO_M:
        # largura absurda = a geometria veio em mm, não em metro
        medida = medir(v * escala)
    if medida and medida[0] > LIMITE_VAO_M:
        return None                       # continua impossível: não é vão
    return medida
