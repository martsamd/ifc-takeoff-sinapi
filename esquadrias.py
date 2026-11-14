"""
esquadrias.py — portas e janelas.

Até aqui o motor CONTAVA portas e janelas e escrevia "não precificado" nas
pendências. Num orçamento de casa isso é o item mais visível depois da alvenaria:
é o que o cliente abre e fecha.

Duas formas de preço no SINAPI, e escolher a errada erra por ordem de grandeza:

  JANELA  — composição por M² (94569, 94570, 94572, 94573, 100674)
            o preço já inclui vidro, batente, ferragens e fixação.

  PORTA   — composição por UNIDADE, como KIT (91330..91337, 100675)
            o kit inclui dobradiça, fechadura e batente. Multiplicar a área da
            porta pelo preço de um kit daria um número sem significado — e
            dividir o kit pela área para "achar o m²" também, porque o kit é
            vendido fechado.

Porta de alumínio existe por m² (91341, veneziana). A de lambri (91338) está
sem preço na base: pedir por ela recusa em vez de inventar.

O que o modelo NÃO diz: padrão (popular/médio) e tipo de folha. Vem da ficha;
sem ficha, presume frisada semi-oca popular de 80 cm — a mais barata e a mais
comum em habitação popular — e declara a presunção.

Códigos conferidos contra a base oficial, com descrição e unidade batendo.
"""
from __future__ import annotations

# janela: por m². preço já inclui vidro e ferragens.
JANELAS = {
    "correr_2_folhas":  "94570",   # 100x120
    "correr_3_folhas":  "94572",   # 2 venezianas + 1 vidro, 100x120
    "correr_4_folhas":  "94573",   # com bandeira, 150x120
    "maxim_ar":         "94569",   # 60x80
    "fixa":             "100674",  # caixilho fixo
}

# porta de madeira: kit por UNIDADE, com dobradiça, fechadura e batente.
PORTAS_MADEIRA = {
    ("frisada", "popular", 70): "91331",
    ("frisada", "popular", 80): "91333",
    ("frisada", "medio", 70):   "91330",
    ("frisada", "medio", 80):   "91332",
    ("veneziana", "popular", 80): "91335",
    ("veneziana", "medio", 80):   "91334",
    ("mexicana", "popular", 80):  "91337",
    ("mexicana", "medio", 80):    "91336",
}

# porta de alumínio: por m²
PORTAS_ALUMINIO = {"veneziana": "91341"}

PADRAO_PORTA = ("frisada", "popular", 80)


def medir_aberturas(caminho_ifc: str) -> dict:
    """Portas (contagem e largura) e janelas (área) direto do modelo.

    Porta é kit por unidade, então o que importa é a contagem e a largura de
    folha. Janela é por m², então o que importa é a área — e a área vem da
    geometria quando o modelo não declara (mesma cascata do vão).
    """
    import ifcopenshell

    from geometria import medidas_do_elemento
    from unidades import escala_do_ifc

    modelo = ifcopenshell.open(caminho_ifc)
    escala, _ = escala_do_ifc(modelo)
    portas, larguras, area_janelas, sem_medida = 0, [], 0.0, 0
    for d in modelo.by_type("IfcDoor"):
        portas += 1
        m = medidas_do_elemento(d, escala)
        if m:
            larguras.append(m[0] * 100)           # cm
        else:
            sem_medida += 1
    for j in modelo.by_type("IfcWindow"):
        m = medidas_do_elemento(j, escala)
        if m:
            area_janelas += m[0] * m[1]
        else:
            sem_medida += 1
    return {"portas": portas, "larguras_cm": larguras,
            "janelas_m2": round(area_janelas, 2),
            "janelas_sem_medida": sum(
                1 for j in modelo.by_type("IfcWindow")
                if not medidas_do_elemento(j, escala)),
            "portas_sem_medida": sem_medida}


def _porta_padrao_para(largura_cm: float | None) -> tuple:
    """Escolhe o kit pela largura, mantendo tipo e padrão do padrão."""
    tipo, padrao, larg = PADRAO_PORTA
    if largura_cm and largura_cm >= 85:
        return (tipo, padrao, 80)
    return (tipo, padrao, 70 if largura_cm and largura_cm <= 75 else 80)


def porta(quantidade: int = 1, tipo: str | None = None, padrao: str | None = None,
          largura_cm: float | None = None) -> dict:
    """Linha de porta de madeira (kit, por unidade)."""
    if not quantidade:
        return {"linhas": [], "avisos": []}
    if tipo is None and padrao is None:
        chave = _porta_padrao_para(largura_cm)
        aviso = ("porta orcada como kit frisada semi-oca POPULAR por PRESUNCAO "
                 "— o modelo nao declara tipo de folha nem padrao; confirme no "
                 "memorial")
    else:
        t = tipo or PADRAO_PORTA[0]
        p = padrao or PADRAO_PORTA[1]
        larg = 80 if (largura_cm or 0) >= 85 else (70 if (largura_cm or 0) <= 75 else 80)
        chave = (t, p, larg)
        aviso = None
    cod = PORTAS_MADEIRA.get(chave)
    if cod is None:
        raise ValueError(
            f"porta {chave} sem kit verificado. Disponíveis: "
            + ", ".join(f"{k[0]}/{k[1]}/{k[2]}cm" for k in PORTAS_MADEIRA))
    linhas = [("Esquadrias", cod,
               f"Porta de madeira {chave[0]} {chave[1]} {chave[2]}x210 cm "
               f"(kit: dobradiça, fechadura, batente)", quantidade, "un")]
    return {"linhas": linhas, "avisos": [aviso] if aviso else []}


def janela(area_m2: float, tipo: str | None = None) -> dict:
    """Linha de janela de alumínio (por m², vidro incluído)."""
    if not area_m2 or area_m2 <= 0:
        return {"linhas": [], "avisos": []}
    tipo = tipo or "correr_2_folhas"
    cod = JANELAS.get(tipo)
    if cod is None:
        raise ValueError(
            f"janela '{tipo}' sem composição verificada. Disponíveis: "
            + ", ".join(sorted(JANELAS)))
    linhas = [("Esquadrias", cod,
               f"Janela de alumínio {tipo.replace('_', ' ')} (vidro incluso)",
               round(area_m2, 2), "m2")]
    avisos = []
    if tipo == "correr_2_folhas":
        avisos.append("janela orcada como correr 2 folhas 100x120 por "
                      "PRESUNCAO — o modelo nao declara tipo de esquadria")
    return {"linhas": linhas, "avisos": avisos}
