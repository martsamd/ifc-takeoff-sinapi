"""
unidades.py — Escala do arquivo IFC.

A lição que custou caro: IFC não tem unidade implícita. O mesmo arquivo pode
declarar metro, milímetro ou centímetro, e a geometria vem nos números crus
daquela unidade. Assumir metro funciona em todo modelo que você mesmo gerou —
e quebra em metade dos exports reais, que saem em milímetro.

Três unidades importam ao orçamento, e o IFC as declara separadamente:

    LENGTHUNIT    comprimento — geometria, espessura, pé-direito
    AREAUNIT      área — IfcQuantityArea, vãos, superfícies
    VOLUMEUNIT    volume — IfcQuantityVolume, concreto

Elas não são intercambiáveis. Um modelo de Revit real traz comprimento em
MILI METRE e área em SQUARE_METRE no mesmo arquivo, e nada obriga que área
seja o quadrado do comprimento. Ler só o comprimento e elevar ao quadrado
acerta por acidente em arquivo de metro e erra por 10⁶ em arquivo de
milímetro.

Quando a unidade não é declarada, o IFC manda derivar do comprimento. Isso
também erra: exportador que escreve volume em LITROS não declara nada. Por
isso a escala daqui é a LEITURA do arquivo; quando ela não existe, o chamador
recebe None e decide com evidência física (ver extrator._coerir_volume), em
vez de receber um número inventado com cara de certo.
"""
from __future__ import annotations

ESCALAS = {
    "METRE": 1.0, "METER": 1.0,
    "MILLIMETRE": 0.001, "MILLIMETER": 0.001,
    "CENTIMETRE": 0.01, "CENTIMETER": 0.01,
    "DECIMETRE": 0.1, "DECIMETER": 0.1,
    "FOOT": 0.3048, "INCH": 0.0254,
}


PREFIXOS = {
    "EXA": 1e18, "PETA": 1e15, "TERA": 1e12, "GIGA": 1e9, "MEGA": 1e6,
    "KILO": 1e3, "HECTO": 1e2, "DECA": 1e1,
    "DECI": 1e-1, "CENTI": 1e-2, "MILLI": 1e-3, "MICRO": 1e-6,
    "NANO": 1e-9, "PICO": 1e-12,
}


def _fator_si(u) -> float | None:
    """Fator de conversão para a base SI, elevado à dimensão da unidade.

    .MILLI. .METRE.        -> 1e-3
    .MILLI. .SQUARE_METRE. -> 1e-6
    .MILLI. .CUBIC_METRE.  -> 1e-9
    """
    nome = (u.Name or "").upper()
    dim = 2 if "SQUARE" in nome else 3 if "CUBIC" in nome else 1
    base_nome = nome.replace("SQUARE_", "").replace("CUBIC_", "")
    base = ESCALAS.get(base_nome)
    if base is None:
        return None
    prefixo = str(getattr(u, "Prefix", "") or "").upper()
    return (base * PREFIXOS.get(prefixo, 1.0)) ** dim


def _unidade(modelo, tipo: str):
    """(fator, nome) da unidade declarada; None se o arquivo não declarar."""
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
                if str(getattr(u, "UnitType", "")) != tipo:
                    continue
                fator = _fator_si(u)
                if fator:
                    prefixo = getattr(u, "Prefix", None) or ""
                    return fator, f"{prefixo}{u.Name or ''}"
    except Exception:                              # noqa: BLE001
        pass
    return None


def escala_do_ifc(modelo) -> tuple[float, str]:
    """
    Devolve (fator_para_metros, nome_da_unidade) do COMPRIMENTO.

    Sem declaração, devolve 1,0 e 'METRE (presumido)' — e o relatório mostra
    que foi presumido, porque um erro de 1000x silencioso é pior que um aviso.
    """
    achado = _unidade(modelo, "LENGTHUNIT")
    if achado:
        return achado
    return 1.0, "METRE (presumido)"


def escala_de_area(modelo) -> tuple[float | None, str]:
    """(fator_para_m², nome). None quando o arquivo não declara AREAUNIT.

    None não é falha: é a informação de que a área precisa ser julgada por
    evidência física. Devolver o quadrado do comprimento aqui seria adivinhar
    com aparência de certeza, e erraria por 10⁶ em arquivo de milímetro que
    declara área em m² — que é exatamente o caso do Revit.
    """
    achado = _unidade(modelo, "AREAUNIT")
    if achado:
        return achado
    return None, "SQUARE_METRE (presumido)"


def escala_de_volume(modelo) -> tuple[float | None, str]:
    """(fator_para_m³, nome). None quando o arquivo não declara VOLUMEUNIT.

    None é o caso comum, e é onde mora o defeito caro: a CoordinationView do
    Revit grava volume em litros sem declarar unidade de volume.
    """
    achado = _unidade(modelo, "VOLUMEUNIT")
    if achado:
        return achado
    return None, "CUBIC_METRE (presumido)"


def unidades_do_ifc(modelo) -> dict:
    """As três escalas de uma vez, com o nome do que foi declarado."""
    comp, nome_c = escala_do_ifc(modelo)
    area, nome_a = escala_de_area(modelo)
    vol, nome_v = escala_de_volume(modelo)
    return {
        "comprimento": comp, "nome_comprimento": nome_c,
        "area": area, "nome_area": nome_a,
        "volume": vol, "nome_volume": nome_v,
    }


def metros(valor: float, escala: float) -> float:
    return valor * escala


# ---------------------------------------------------------------------------
# A única junta onde um fator 100 pode entrar sem ninguém ver: a geometria do
# IFC está SEMPRE em metros (geometria.retangulo_da_parede documenta isso), e o
# orçamento trabalha em centímetros, porque a tabela SINAPI de bloco é em cm.
# Quem converte é esta função, e só ela. A espessura escrita no nome do tipo
# ("(417mm)") não entra em conta nenhuma: é texto de conferência.
# ---------------------------------------------------------------------------
def metros_para_cm(valor_m: float) -> float:
    return round(valor_m * 100.0, 1)


def mm_para_cm(valor_mm: float) -> float:
    """LayerThickness do IFC vem em milímetros."""
    return round(valor_mm / 10.0, 1)
