"""
alvenaria.py — Decomposição da parede em insumos: bloco, canaleta, graute, aço,
chapisco, reboco e gesso.

Por que isso existe: o SINAPI tem duas formas de orçar parede, e confundir as
duas é o erro clássico.

  COMPOSIÇÃO SINTÉTICA — "alvenaria de vedação de bloco cerâmico, esp. 14 cm"
  já inclui bloco + argamassa + mão de obra, por m². Simples e é o que o
  orçamento preliminar usa. Se você somar bloco por fora, conta duas vezes.

  COMPOSIÇÃO ANALÍTICA — você abre em insumo: 16,7 blocos/m², argamassa em m³,
  canaleta em metro linear nas vergas, graute em m³, aço do graute em kg,
  chapisco e reboco por face, gesso onde especificado. É o que o orçamento
  executivo exige, e é o que este módulo faz.

O que vem do modelo (IFC): área da parede e, quando modelados, os vãos.
O que NÃO vem do modelo e precisa de especificação: se a parede é interna ou
externa, o tipo de bloco, a espessura do revestimento, se tem gesso, se a
alvenaria é estrutural. Isso é memorial descritivo, não geometria.
"""
from __future__ import annotations

from dataclasses import dataclass, field

# espessura da parede (cm) -> bloco cerâmico correspondente.
# Mora aqui, e não em ficha.py: o plano de fiadas (execucao.py) e o orçamento
# (ficha.py) precisam da mesma tabela, e enquanto ela viveu na ficha o
# execucao importava a ficha dentro de função para não fechar ciclo.
BLOCO_POR_ESPESSURA = {9: "9x19x29", 14: "14x19x29", 19: "19x19x39"}

# dimensões nominais do bloco cerâmico mais comum em São Paulo (cm)
BLOCOS = {
    "9x19x29":  {"largura": 9.0,  "altura": 19.0, "comprimento": 29.0},
    "14x19x29": {"largura": 14.0, "altura": 19.0, "comprimento": 29.0},
    "14x19x39": {"largura": 14.0, "altura": 19.0, "comprimento": 39.0},
    "19x19x39": {"largura": 19.0, "altura": 19.0, "comprimento": 39.0},
}

JUNTA_CM = 1.0            # junta de assentamento usual
ESP_CHAPISCO_CM = 0.5     # chapisco rolado
ESP_REBOCO_CM = 1.5       # reboco / massa única
ESP_GESSO_CM = 0.3        # gesso liso


@dataclass
class Vao:
    largura_m: float
    altura_m: float
    tipo: str = "porta"          # porta | janela | portao


@dataclass
class Parede:
    area_m2: float
    altura_m: float
    bloco: str = "14x19x29"
    faces_chapisco: int = 2      # 2 = interna e externa, 1 = só um lado, 0 = nenhuma
    faces_reboco: int = 2
    gesso_interno: bool = False  # gesso só em face interna
    vaos: list[Vao] = field(default_factory=list)
    estrutural: bool = False     # alvenaria estrutural exige graute e aço contínuos


def decompor(p: Parede) -> dict:
    b = BLOCOS[p.bloco]
    passo_h = (b["altura"] + JUNTA_CM) / 100
    passo_c = (b["comprimento"] + JUNTA_CM) / 100
    blocos_m2 = 1 / (passo_h * passo_c)

    area_vaos = sum(v.largura_m * v.altura_m for v in p.vaos)
    area_liquida = max(p.area_m2 - area_vaos, 0.0)

    blocos = area_liquida * blocos_m2

    # argamassa de assentamento: junta horizontal e vertical, espessura = largura do bloco
    esp_m = b["largura"] / 100
    vol_junta_h = (area_liquida / passo_h) * JUNTA_CM / 100 * esp_m      # filetes horizontais
    vol_junta_v = (area_liquida / (passo_h * passo_c)) * passo_h * JUNTA_CM / 100 * esp_m
    argamassa_m3 = vol_junta_h + vol_junta_v

    # vergas e contravergas: vão + 30 cm de apoio em cada lado
    canaleta_m = sum(v.largura_m + 0.60 for v in p.vaos if v.tipo in ("porta", "janela"))
    # contraverga só em janela; porta leva verga e, em alvenaria estrutural, contraverga
    canaleta_m += sum(v.largura_m + 0.60 for v in p.vaos if v.tipo == "janela")

    # graute dentro da canaleta (seção útil ~ 0,14 x 0,14 m no bloco de 14)
    secao_graute = (b["largura"] - 4.0) / 100 * (b["altura"] - 5.0) / 100
    graute_m3 = canaleta_m * secao_graute if (p.vaos or p.estrutural) else 0.0
    if p.estrutural:
        # graute também nos cantos e a cada 2 m de parede
        graute_m3 += (p.area_m2 / p.altura_m) / 2.0 * secao_graute * p.altura_m

    # aço do graute: 1 barra de 10 mm por canaleta + transpasse
    aco_kg = canaleta_m * 0.617

    chapisco_m2 = area_liquida * p.faces_chapisco
    reboco_m2 = area_liquida * p.faces_reboco
    gesso_m2 = area_liquida if p.gesso_interno else 0.0

    return {
        "area_bruta_m2": round(p.area_m2, 2),
        "area_vaos_m2": round(area_vaos, 2),
        "area_liquida_m2": round(area_liquida, 2),
        "blocos_un": round(blocos, 0),
        "blocos_por_m2": round(blocos_m2, 2),
        "argamassa_m3": round(argamassa_m3, 3),
        "canaletas_m": round(canaleta_m, 2),
        "graute_m3": round(graute_m3, 3),
        "aco_graute_kg": round(aco_kg, 2),
        "chapisco_m2": round(chapisco_m2, 2),
        "reboco_m2": round(reboco_m2, 2),
        "gesso_m2": round(gesso_m2, 2),
    }


def relatorio(nome: str, p: Parede) -> str:
    d = decompor(p)
    linhas = [f"{nome}  —  bloco {p.bloco}"
              + ("  [ESTRUTURAL]" if p.estrutural else "  [vedação]"),
              "-" * 62]
    for rotulo, chave, un in (
            ("área bruta", "area_bruta_m2", "m²"),
            ("área de vãos", "area_vaos_m2", "m²"),
            ("área líquida", "area_liquida_m2", "m²"),
            ("blocos", "blocos_un", "un"),
            ("argamassa de assentamento", "argamassa_m3", "m³"),
            ("canaletas (verga/contraverga)", "canaletas_m", "m"),
            ("graute", "graute_m3", "m³"),
            ("aço do graute", "aco_graute_kg", "kg"),
            ("chapisco", "chapisco_m2", "m²"),
            ("reboco", "reboco_m2", "m²"),
            ("gesso", "gesso_m2", "m²")):
        linhas.append(f"{rotulo:<32}{d[chave]:>12,.2f} {un}")
    linhas.append(f"{'equivalente em blocos/m²':<32}{d['blocos_por_m2']:>12,.2f} un")
    return "\n".join(linhas).replace(",", "X").replace(".", ",").replace("X", ".")


if __name__ == "__main__":
    # caso real: a casa de teste tem 100,80 m² de parede (4 paredes de 2,80 m)
    externa = Parede(area_m2=100.80, altura_m=2.80, bloco="14x19x29",
                     faces_chapisco=2, faces_reboco=2, gesso_interno=False,
                     vaos=[Vao(0.90, 2.10, "porta"), Vao(1.20, 1.20, "janela")])
    print(relatorio("Alvenaria de vedação — casa de teste", externa))
    print()
    interna = Parede(area_m2=40.00, altura_m=2.80, bloco="9x19x29",
                     faces_chapisco=2, faces_reboco=2, gesso_interno=True,
                     vaos=[Vao(0.80, 2.10, "porta")])
    print(relatorio("Alvenaria interna com gesso", interna))
