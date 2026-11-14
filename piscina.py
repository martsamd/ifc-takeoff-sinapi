"""
piscina.py — piscina enterrada de concreto, montada por partes.

O SINAPI **não tem** composição de piscina. Não existe "piscina m²" na tabela,
do mesmo jeito que não existe "parede de concreto m²". Quem orça piscina monta
de partes, e é o que este módulo faz — com cada parte vindo de uma composição
verificada, e as que não têm código declaradas como pendência em vez de
estimadas.

Partes com composição oficial conferida:
  lastro de concreto magro 5 cm                     95241   m²
  concreto projetado 10 cm armado com fibras         91084   m²
  concreto projetado 7 cm armado com tela            91086   m²
  concreto projetado 10 cm armado com tela           91087   m²
  revestimento em pastilha de porcelana 5x5          87244   m²

Partes SEM composição nesta tabela — recusadas, não estimadas:
  escavação e bota-fora            (depende do solo e do acesso; é cotação)
  impermeabilização de piscina     (o SINAPI tem grupo de impermeabilização,
                                    mas não achei composição específica de
                                    piscina enterrada com preço confirmado)
  borda / filo da piscina          (120354 apareceu em orçamento público, a
                                    base não devolveu preço)
  casa de máquinas, hidráulica e aquecimento  (projeto específico)

Ou seja: o que sai daqui é a ESTRUTURA e o REVESTIMENTO da piscina. Em orçamento
de casa isso é a maior parte do custo, mas não é a piscina pronta — e a pendência
diz isso com essas palavras.
"""
from __future__ import annotations

PROJETADO = {
    # (espessura_cm, armadura) -> código. Orçamento de residência usa 7 cm com
    # tela; 10 cm com fibra é para contenção e piscina de grande porte.
    (7, "tela"): "91086",
    (10, "tela"): "91087",
    (10, "fibra"): "91084",
}
LASTRO = "95241"          # concreto magro 5 cm
PASTILHA = "87244"        # porcelana 5x5, aplicada em parede/alicerce

PENDENTES_SEMPRE = (
    "escavacao e bota-fora",
    "impermeabilizacao da piscina",
    "borda / filo",
    "casa de maquinas, hidraulica e aquecimento",
)


def receita(espelho_m2: float, profundidade_m: float = 1.4,
            paredes_m2: float | None = None,
            projetado_cm: int = 7, armadura: str = "tela") -> dict:
    """Estrutura e revestimento de uma piscina enterrada.

    espelho_m2: área da superfície de água.
    profundidade_m: profundidade média (1,4 m é o comum em piscina de casa).
    paredes_m2: área de parede, quando o modelo tem. Sem ela, o módulo presume
    piscina quadrada — e diz que presumiu.

    Não devolve preço total: devolve linhas de composição para o orçamento somar.
    """
    if not espelho_m2 or espelho_m2 <= 0:
        raise ValueError("piscina sem área de espelho d'água")

    cod = PROJETADO.get((projetado_cm, armadura))
    if cod is None:
        raise ValueError(
            f"concreto projetado {projetado_cm} cm / {armadura} sem composição "
            f"verificada. Disponíveis: "
            + ", ".join(f"{e}cm/{a}" for e, a in PROJETADO))

    avisos: list[str] = []
    paredes = paredes_m2
    if paredes is None:
        lado = espelho_m2 ** 0.5
        paredes = 4 * lado * profundidade_m
        avisos.append(
            f"area de parede da piscina PRESUMIDA por perimetro quadrado "
            f"(lado {lado:.2f} m x profundidade {profundidade_m:.2f} m = "
            f"{paredes:.2f} m2) — o modelo nao declara a forma")

    area_concreto = espelho_m2 + paredes
    linhas = [
        ("Piscina", LASTRO, "Lastro de concreto magro 5 cm (fundo)",
         round(espelho_m2, 2), "m2"),
        ("Piscina", cod,
         f"Concreto projetado {projetado_cm} cm armado com {armadura} "
         f"(fundo + paredes)", round(area_concreto, 2), "m2"),
        ("Piscina", PASTILHA, "Revestimento em pastilha de porcelana 5x5",
         round(area_concreto, 2), "m2"),
    ]
    avisos.append("NAO INCLUIDO: " + "; ".join(PENDENTES_SEMPRE))
    return {"linhas": linhas, "avisos": avisos,
            "espelho_m2": espelho_m2, "paredes_m2": round(paredes, 2),
            "profundidade_m": profundidade_m}
