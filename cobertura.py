"""
cobertura.py — telhado e madeiramento, por m² de projeção horizontal.

O SINAPI separa cobertura em dois grupos, e os dois são por m²:

    Telhamento para cobertura         50 composições (telha)
    Estrutura e trama para cobertura  121 composições (madeira ou aço)

A telha e a trama são composições DIFERENTES e ambas são necessárias: telhamento
não inclui madeiramento. Orçar só a telha subestima o telhado em cerca de 40%.

Tipologias de telha no SINAPI (levantadas no caderno técnico do grupo):
  cerâmica de encaixe (portuguesa, francesa, romana)
  cerâmica capa-canal (colonial, plan, paulista)
  vidro de encaixe (francesa), concreto de encaixe
  ondulada de fibrocimento, fibra de vidro, estrutural de fibrocimento
  aço zincado trapezoidal, metálica termoacústica, PVC, policarbonato alveolar

O QUE O MODELO NÃO DIZ: tipo de telha e número de águas. Um IfcRoof traz
geometria, não especificação — "telha cerâmica tipo portuguesa, 2 águas" é
memorial descritivo. Então isso vem da ficha, e quando não vier o módulo
PRESUME cerâmica portuguesa de 2 águas (a mais comum em casa brasileira) e
declara a presunção em vez de escondê-la.

Todos os códigos abaixo foram conferidos contra a base oficial, com descrição
batendo. Os que não estão aqui não estão aqui porque não existem com preço:
  - cerâmica tipo francesa e romana: o grupo tem, a base não devolveu preço
  - concreto ≤ 2 águas: só a de >2 águas respondeu
  - vidro, PVC e policarbonato: idem
Pedir por esses recusa, em vez de cair silenciosamente em outra telha.
"""
from __future__ import annotations

# tipo -> {2 águas, mais de 2 águas}. Código ausente = recusa.
TELHAMENTO = {
    "ceramica_portuguesa":   {"ate2": "94195", "mais2": "94198"},
    "ceramica_colonial":     {"ate2": "94201", "mais2": "94204"},
    "concreto":              {"mais2": "94192"},
    "fibrocimento":          {"ate2": "94210"},
    "fibrocimento_curto":    {"ate2": "94207"},
    "aco":                   {"ate2": "94213"},
    "termoacustica":         {"ate2": "94216"},
    "estrutural_fibrocimento": {"ate2": "94218"},
}

# trama de madeira correspondente ao telhamento.
# ripas+caibros+terças (92539/92540) é a trama completa, para telha cerâmica ou
# de concreto; para fibrocimento/metálica basta a trama de terças (92543).
TRAMA = {
    "ceramica_portuguesa":   {"ate2": "92539", "mais2": "92540"},
    "ceramica_colonial":     {"ate2": "92539", "mais2": "92540"},
    "concreto":              {"ate2": "92539", "mais2": "92540"},
    "fibrocimento":          {"ate2": "92543"},
    "fibrocimento_curto":    {"ate2": "92543"},
    "aco":                   {"ate2": "92543"},
    "termoacustica":         {"ate2": "92543"},
    "estrutural_fibrocimento": {"ate2": "92544"},
}

# tesoura inteira de madeira por vão (m). Unidade UN, não m².
TESOURA_MADEIRA = {
    3: "92545", 4: "92546", 5: "92547", 6: "92548", 7: "92549",
    8: "92550", 9: "92551", 10: "92552", 11: "92553", 12: "92554",
}

PADRAO = {"telha": "ceramica_portuguesa", "aguas": 2}


def _chave_aguas(aguas: int) -> str:
    return "ate2" if aguas <= 2 else "mais2"


def medir_cobertura(caminho_ifc: str) -> dict:
    """Área de PROJEÇÃO do telhado, direto do modelo.

    IfcRoof e IfcSlab com PredefinedType ROOF. Área em planta: a inclinação é
    do memorial, não do arquivo — o caderno do SINAPI usa 30% para cerâmica e
    10% para fibrocimento, e área inclinada é sempre maior que a projetada.
    """
    import ifcopenshell

    from acabamentos import area_planta

    modelo = ifcopenshell.open(caminho_ifc)
    telhados = list(modelo.by_type("IfcRoof"))
    telhados += [s for s in modelo.by_type("IfcSlab")
                 if str(getattr(s, "PredefinedType", "") or "") == "ROOF"]
    areas, falhas = [], 0
    for el in telhados:
        try:
            a = area_planta(el)
        except Exception:                          # noqa: BLE001
            a = None
        if a:
            areas.append(float(a))
        else:
            falhas += 1
    return {"area_m2": round(sum(areas), 2), "medidos": len(areas),
            "elementos": len(telhados), "sem_area": falhas}


def receita(area_m2: float, telha: str | None = None, aguas: int = 2,
            inclinacao_informada: bool = False,
            vao_tesoura_m: float | None = None) -> dict:
    """Linhas de orçamento de um telhado, em m² de projeção horizontal.

    area_m2: área de projeção (planta), não área inclinada. O SINAPI mede o
    telhado executado; a conversão projeção -> inclinada é do memorial (30% de
    inclinação para cerâmica, 10% para fibrocimento, conforme o caderno).
    """
    telha = telha or PADRAO["telha"]
    if telha not in TELHAMENTO:
        raise ValueError(
            f"telha '{telha}' sem composição verificada nesta tabela. "
            f"Disponíveis: {', '.join(sorted(TELHAMENTO))}")

    chave = _chave_aguas(aguas)
    cod_telha = TELHAMENTO[telha].get(chave)
    if not cod_telha:
        raise ValueError(
            f"telha '{telha}' não tem composição verificada para "
            f"{'até 2' if aguas <= 2 else 'mais de 2'} águas")

    cod_trama = TRAMA[telha].get(chave)
    if not cod_trama:
        raise ValueError(f"trama de madeira para '{telha}' ({aguas} águas) "
                         f"não está mapeada")

    linhas = [
        ("Cobertura", cod_trama, f"Trama de madeira — {telha}, {aguas} água(s)",
         round(area_m2, 2), "m2"),
        ("Cobertura", cod_telha, f"Telhamento — {telha}, {aguas} água(s)",
         round(area_m2, 2), "m2"),
    ]

    avisos: list[str] = []
    if telha == PADRAO["telha"] and aguas == PADRAO["aguas"]:
        avisos.append("telhado orcado como ceramica portuguesa de 2 aguas por "
                      "PRESUNCAO — o modelo nao declara tipo de telha nem "
                      "numero de aguas; confirme no memorial")

    if vao_tesoura_m:
        vao = max(TESOURA_MADEIRA)
        for v in sorted(TESOURA_MADEIRA):
            if vao_tesoura_m <= v:
                vao = v
                break
        if vao_tesoura_m > max(TESOURA_MADEIRA):
            avisos.append(f"vão de {vao_tesoura_m:.1f} m excede a maior tesoura "
                          f"tabelada ({max(TESOURA_MADEIRA)} m): estrutura de "
                          f"cobertura fora do escopo do SINAPI")
        else:
            # uma tesoura a cada ~2 m de extensão, prática usual em telhado
            # cerâmico; declarado como premissa, não como medição
            qtd = max(round(area_m2 / (2.0 * vao), 0), 1)
            linhas.append(("Cobertura", TESOURA_MADEIRA[vao],
                           f"Tesoura de madeira — vão {vao} m ({qtd} un. "
                           f"a cada 2 m, premissa)", qtd, "un"))

    if not inclinacao_informada:
        avisos.append("área de projeção usada como área de telhado: cerâmica "
                      "costuma ter 30% de inclinação e fibrocimento 10% — a "
                      "área inclinada é maior que a projetada")
    return {"linhas": linhas, "avisos": avisos, "telha": telha, "aguas": aguas}
