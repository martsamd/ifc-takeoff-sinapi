"""
concreto.py — parede de concreto moldada in loco: composição composta.

O SINAPI **não tem** composição de parede de concreto por m². Tem as três partes
separadas, e é assim que se orça:

    concretagem   99432 (unifamiliar) / 99435 (multifamiliar)   por M3
    fôrma         102576 (unifamiliar) / 102573 (multifamiliar) por M2
    armação       aço CA-50 por KG (92765), quantidade pela NBR 16055 §17.3.1

Códigos conferidos em nov/2026 na tabela SINAPI (Caixa/IBGE), com a descrição
oficial batendo: "FÔRMAS MANUSEÁVEIS DE ALUMÍNIO PARA PAREDES DE CONCRETO
MOLDADAS IN LOCO, DE EDIFICAÇÕES UNIFAMILIARES, EM PAREDES. AF_11/2024".

Duas decisões geométricas, ambas declaradas:
  - fôrma = 2 m² por m² de parede (duas faces);
  - volume = área × espessura.

A armação é o único número que não sai da geometria, e vem da norma:

    ABNT NBR 16055:2022, §17.3.1 — seção mínima de aço
      armadura vertical (CA-60):  0,09% da seção de concreto
      armadura horizontal:        0,15% da seção de concreto
      até 2 pavimentos:           66% desses valores
      armadura dupla:             0,09% vertical aplicado a CADA face

Com 7.850 kg/m³ de aço: 18,84 kg/m³ (face única) e 25,90 kg/m³ (face dupla);
12,43 e 17,09 kg/m³ em construção de até dois pavimentos.

ATENÇÃO: é o MÍNIMO DE NORMA, não a prática de projeto. Armadura de projeto em
parede de concreto costuma ficar acima disso. O valor usado vai para a pendência
do orçamento com essa ressalva, e pode ser sobrescrito por `taxa_kg_m3`.
"""
from __future__ import annotations

DENSIDADE_ACO = 7850.0          # kg/m³

# Seções mínimas da NBR 16055:2022 §17.3.1, em % da seção de concreto
PCT_VERTICAL = 0.09
PCT_HORIZONTAL = 0.15
REDUCAO_ATE_DOIS_PAVIMENTOS = 0.66

CONCRETAGEM = {"unifamiliar": "99432", "multifamiliar": "99435"}
FORMA = {"unifamiliar": "102576", "multifamiliar": "102573"}
ACO = "92765"

FORMA_POR_M2 = 2.0              # duas faces


def taxa_aco_kg_m3(armadura_dupla: bool = False,
                   ate_dois_pavimentos: bool = True) -> float:
    """Armadura mínima da NBR 16055 §17.3.1 convertida para kg/m³ de concreto."""
    pct = PCT_VERTICAL * (2 if armadura_dupla else 1) + PCT_HORIZONTAL
    if ate_dois_pavimentos:
        pct *= REDUCAO_ATE_DOIS_PAVIMENTOS
    return round(pct / 100.0 * DENSIDADE_ACO, 2)


def receita(area_m2: float, espessura_cm: float | None,
            tipo: str = "unifamiliar", armadura_dupla: bool = False,
            ate_dois_pavimentos: bool = True,
            taxa_kg_m3: float | None = None) -> dict:
    """Devolve as três linhas de orçamento de uma parede de concreto.

    tipo: 'unifamiliar' (99432/102576) ou 'multifamiliar' (99435/102573).
    """
    if tipo not in CONCRETAGEM:
        raise ValueError(f"tipo de edificação inválido: {tipo}")
    if not espessura_cm or espessura_cm <= 0:
        raise ValueError("parede de concreto sem espessura: não há como medir volume")

    esp_m = espessura_cm / 100.0
    volume = area_m2 * esp_m
    area_forma = area_m2 * FORMA_POR_M2
    taxa = taxa_kg_m3 if taxa_kg_m3 is not None else taxa_aco_kg_m3(
        armadura_dupla, ate_dois_pavimentos)
    aco_kg = volume * taxa

    ressalva = (
        f"armação pelo MÍNIMO da NBR 16055 §17.3.1 ({taxa:.1f} kg/m³): "
        "armadura de projeto costuma ser maior — confirmar no projeto estrutural"
        if taxa_kg_m3 is None else
        f"armação pela taxa informada ({taxa:.1f} kg/m³)")

    return {
        "volume_m3": round(volume, 4),
        "forma_m2": round(area_forma, 2),
        "aco_kg": round(aco_kg, 2),
        "taxa_aco_kg_m3": taxa,
        "ressalva": ressalva,
        "linhas": [
            ("Concreto", CONCRETAGEM[tipo],
             "Concretagem de parede (bombeável, fck 25 MPa)", round(volume, 2), "m3"),
            ("Fôrma", FORMA[tipo],
             "Fôrma de alumínio para parede, duas faces", round(area_forma, 2), "m2"),
            ("Armação", ACO,
             f"Aço CA-50 — mínimo NBR 16055 §17.3.1 ({taxa:.1f} kg/m³)",
             round(aco_kg, 2), "kg"),
        ],
    }
