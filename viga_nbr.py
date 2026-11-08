"""
viga_nbr.py — Dimensionamento de viga retangular de concreto armado pela NBR 6118:2014.

Este é o pedaço que substitui as tabelas da aula: flexão simples, cisalhamento e
taxas mínimas. A saída já escolhe bitola comercial e fecha a planilha de aço.

O que ele NÃO faz, de propósito:
  - não escolhe o esquema estrutural nem as combinações de carga;
  - não trata flambagem lateral, fadiga, sismo nem situações especiais;
  - não substitui a conferência do engenheiro responsável.

Ou seja: automatiza a conta, não o julgamento. É a diferença entre uma ferramenta
útil e um risco de ART.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

# aço CA-50 e bitolas comerciais (mm)
FYk = 500.0            # MPa
BITOLAS = [5.0, 6.3, 8.0, 10.0, 12.5, 16.0, 20.0, 25.0]
AREA_BITOLA = {d: math.pi * (d / 10) ** 2 / 4 for d in BITOLAS}   # cm2 por barra


@dataclass
class Viga:
    b: float           # largura (cm)
    h: float           # altura total (cm)
    d: float           # altura útil (cm)
    fck: float         # MPa
    Mk: float          # momento característico (kNm)
    Vk: float          # cortante característico (kN)
    cobrimento: float = 2.5
    resultado: dict = field(default_factory=dict)


def _max_barras_por_camada(b: float, cobrimento: float, fi_mm: float,
                           espaco_livre: float = 2.0) -> int:
    """Quantas barras de uma bitola cabem em uma camada, respeitando o espaçamento."""
    disponivel = b - 2 * cobrimento                 # cm
    fi = fi_mm / 10.0                               # cm
    n = 1
    while (n * fi + (n - 1) * espaco_livre) <= disponivel:
        n += 1
    return max(n - 1, 1)


def _barras(as_necessario: float, b: float = 100.0, cobrimento: float = 2.5,
            bitolas=BITOLAS) -> tuple[float, int, float]:
    """
    Escolhe a combinação comercial que atende, cabe na largura e usa a menor área.

    Só área não resolve: 9 barras de 10 mm têm mais aço que 4 de 16 mm e não cabem
    numa viga de 20 cm. A tabela da aula dá a área; a escolha da bitola é detalhamento.
    """
    melhor = None
    for d in bitolas:
        maximo = _max_barras_por_camada(b, cobrimento, d)
        for n in range(2, maximo + 1):
            area = n * AREA_BITOLA[d]
            if area >= as_necessario:
                if melhor is None or area < melhor[2]:
                    melhor = (d, n, area)
                break
    if melhor is None:                              # não cabe em uma camada
        for d in reversed(bitolas):
            maximo = _max_barras_por_camada(b, cobrimento, d)
            for n in range(2, maximo + 1):
                area = n * AREA_BITOLA[d]
                if area >= as_necessario:
                    if melhor is None or area < melhor[2]:
                        melhor = (d, n, area)
                    break
    if melhor is None:
        melhor = (25.0, 12, 12 * AREA_BITOLA[25.0])
    return melhor


def dimensionar(v: Viga) -> dict:
    fck = v.fck / 10.0                 # MPa -> kN/cm2
    fcd = fck / 1.4
    fyd = (FYk / 10.0) / 1.15          # kN/cm2
    Md = 1.4 * v.Mk * 100              # kNm -> kNcm

    # --- flexão simples (domínio 2/3), bloco retangular 0,8x ---
    a = 0.272 * fcd * v.b             # coeficiente de x^2
    bb = 0.68 * fcd * v.b * v.d       # coeficiente de x
    disc = bb ** 2 - 4 * a * Md
    if disc < 0:
        raise ValueError("seção insuficiente: aumente a altura ou o fck")
    x = (bb - math.sqrt(disc)) / (2 * a)
    xd = x / v.d
    As = Md / (fyd * (v.d - 0.4 * x))
    As_min = 0.0015 * v.b * v.h                    # 0,15% Ac (taxa mínima de flexão)
    As_adot = max(As, As_min)
    bit_f, n_f, area_f = _barras(As_adot, b=v.b, cobrimento=v.cobrimento)

    # --- cisalhamento ---
    VSd = 1.4 * v.Vk
    alfa_v2 = 1 - fck / 25.0                        # fck em kN/cm2 -> 1 - fck(MPa)/250
    VRd2 = 0.27 * alfa_v2 * fcd * v.b * v.d
    fctm = 0.3 * (v.fck ** (2 / 3)) / 10.0          # kN/cm2
    fctd = 0.7 * fctm / 1.4
    Vc = 0.6 * fctd * v.b * v.d
    Asw_min = 0.2 * fctm / (FYk / 10.0) * v.b       # cm2/cm
    Vsw = max(VSd - Vc, 0.0)
    Asw = Vsw / (0.9 * v.d * fyd)                   # cm2/cm
    asw_cm2_m = max(Asw, Asw_min) * 100             # por metro

    # estribo de 2 ramos, bitola 5 mm: espaçamento que atende
    arm_ramo = AREA_BITOLA[5.0]
    s = 2 * arm_ramo / (asw_cm2_m / 100) if asw_cm2_m > 0 else 20.0
    s = min(s, 20.0)                                # limite prático de projeto
    s = max(math.floor(s / 2.5) * 2.5, 7.5)         # arredonda para múltiplo de 2,5

    return {
        "Md_kNm": round(Md / 100, 2),
        "x_cm": round(x, 2),
        "x_d": round(xd, 3),
        "dominio_ok": xd <= 0.45,                   # ductilidade (fck <= 50 MPa)
        "As_cm2": round(As, 2),
        "As_min_cm2": round(As_min, 2),
        "As_adotado_cm2": round(area_f, 2),
        "armadura_flexao": f"{n_f} φ {bit_f:.1f} mm",
        "VSd_kN": round(VSd, 2),
        "VRd2_kN": round(VRd2, 2),
        "esmagamento_ok": VSd <= VRd2,
        "Vc_kN": round(Vc, 2),
        "Asw_cm2_m": round(asw_cm2_m, 2),
        "estribo": f"φ 5.0 mm c/ {s:.1f} cm (2 ramos)",
        "taxa_aco_kg_m3": None,
    }


def planilha(v: Viga) -> str:
    r = dimensionar(v)
    v.resultado = r
    altura_util = v.h - v.cobrimento

    linhas = [
        f"VIGA {v.b:.0f} x {v.h:.0f} cm   |   fck {v.fck:.0f} MPa   |   CA-50",
        "-" * 58,
        f"momento de cálculo Md      {r['Md_kNm']:>8.2f} kNm",
        f"posição da linha neutra    {r['x_cm']:>8.2f} cm   (x/d = {r['x_d']:.3f})",
        f"domínio 2/3 (x/d <= 0,45)  {'OK' if r['dominio_ok'] else 'REPROVADO'}",
        "",
        f"As calculado               {r['As_cm2']:>8.2f} cm²",
        f"As mínimo (0,15% Ac)       {r['As_min_cm2']:>8.2f} cm²",
        f"As adotado                 {r['As_adotado_cm2']:>8.2f} cm²   ->  {r['armadura_flexao']}",
        "",
        f"cortante VSd               {r['VSd_kN']:>8.2f} kN",
        f"VRd2 (esmagamento)         {r['VRd2_kN']:>8.2f} kN   "
        f"{'OK' if r['esmagamento_ok'] else 'REPROVADO'}",
        f"parcela do concreto Vc     {r['Vc_kN']:>8.2f} kN",
        f"Asw                        {r['Asw_cm2_m']:>8.2f} cm²/m   ->  {r['estribo']}",
        "",
        f"altura útil adotada        {altura_util:>8.2f} cm (h - cobrimento)",
    ]
    return "\n".join(linhas)


if __name__ == "__main__":
    exemplos = [
        Viga(b=20, h=50, d=45, fck=25, Mk=80, Vk=60),
        Viga(b=15, h=40, d=35, fck=30, Mk=45, Vk=40),
        Viga(b=30, h=70, d=64, fck=35, Mk=320, Vk=150),
    ]
    for v in exemplos:
        print(planilha(v))
        print()
