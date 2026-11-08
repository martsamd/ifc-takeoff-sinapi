"""
unidades.py — Escala do arquivo IFC.

A lição que custou caro: IFC não tem unidade implícita. O mesmo arquivo pode
declarar metro, milímetro ou centímetro, e a geometria vem nos números crus
daquela unidade. Assumir metro funciona em todo modelo que você mesmo gerou —
e quebra em metade dos exports reais, que saem em milímetro.

Aqui a escala é lida do IfcUnitAssignment do projeto. Se não houver declaração,
assume metro e avisa, em vez de fingir certeza.
"""
from __future__ import annotations

ESCALAS = {
    "METRE": 1.0, "METER": 1.0,
    "MILLIMETRE": 0.001, "MILLIMETER": 0.001,
    "CENTIMETRE": 0.01, "CENTIMETER": 0.01,
    "DECIMETRE": 0.1, "DECIMETER": 0.1,
    "FOOT": 0.3048, "INCH": 0.0254,
}


def escala_do_ifc(modelo) -> tuple[float, str]:
    """
    Devolve (fator_para_metros, nome_da_unidade).

    Percorre as unidades atribuídas ao projeto e pega a de comprimento.
    Sem declaração, devolve 1,0 e 'METRE (presumido)' — e o relatório mostra
    que foi presumido, porque um erro de 1000x silencioso é pior que um aviso.
    """
    try:
        for proj in modelo.by_type("IfcProject"):
            # UnitsInContext é UM objeto IfcUnitAssignment, não uma coleção:
            # iterar sobre ele lançava exceção e caía silenciosamente no padrão.
            ua = getattr(proj, "UnitsInContext", None)
            if ua is None:
                continue
            for u in getattr(ua, "Units", []) or []:
                    if not u.is_a("IfcSIUnit"):
                        continue
                    if str(getattr(u, "UnitType", "")) != "LENGTHUNIT":
                        continue
                    nome = (u.Name or "METRE").upper()
                    prefixo = getattr(u, "Prefix", None)
                    if prefixo:
                        nome = f"{prefixo}{nome}"
                    fator = ESCALAS.get(nome)
                    if fator:
                        return fator, nome
    except Exception:                              # noqa: BLE001
        pass
    return 1.0, "METRE (presumido)"


def metros(valor: float, escala: float) -> float:
    return valor * escala
