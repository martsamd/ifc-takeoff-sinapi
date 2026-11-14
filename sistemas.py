"""
sistemas.py — detecção de sistema construtivo de parede e escolha de composição.

O problema que este módulo resolve: o motor antigo tinha UMA composição
(103346, alvenaria de bloco cerâmico) e escolhia o bloco pela espessura mais
próxima. Uma parede de drywall de 12,5 cm virava bloco cerâmico 14x19x29 e o
orçamento saía com o sistema trocado — sem alerta, com veredito "pode orçar".

Três resultados possíveis, e a diferença entre eles é o valor do módulo:

  EXATO       sistema reconhecido com material declarado -> composição SINAPI
  APROXIMADO  sistema inferido (bloco de silicato, ou nome do tipo de parede
              quando o material não foi declarado) -> orça, mas emite pendência
  RECUSAR     sistema desconhecido, ou sem composição SINAPI (steel frame,
              wood frame, parede de concreto moldada) -> não orça, declara

Nunca assumir bloco cerâmico por omissão.

Códigos conferidos em nov/2026 na tabela SINAPI (Caixa/IBGE) via
buscadorsinapi.com.br e sinapi.eng.br. Cada um carrega a referência AF.
"""
from __future__ import annotations

from dataclasses import dataclass, field

# ---------------------------------------------------------------------------
# Composições por sistema e espessura: (sistema, cm) -> {sem_vao, com_vao}
# ---------------------------------------------------------------------------
COMPOSICOES: dict[str, dict[float, dict[str, str]]] = {
    # Alvenaria de vedação — bloco cerâmico furado (AF_12/2021)
    "ceramico": {
        9.0: {"sem_vao": "103322", "com_vao": "103322"},
        11.5: {"sem_vao": "103330", "com_vao": "103330"},
        14.0: {"sem_vao": "103346", "com_vao": "103346"},
        19.0: {"sem_vao": "103326", "com_vao": "103326"},
    },
    # Alvenaria de vedação — bloco vazado de concreto (AF_12/2021)
    "bloco_concreto": {
        9.0: {"sem_vao": "103316", "com_vao": "103316"},
        14.0: {"sem_vao": "103342", "com_vao": "103342"},
        19.0: {"sem_vao": "103320", "com_vao": "103320"},
    },
    # Alvenaria estrutural — bloco de concreto FBK 14 (AF_07/2026)
    "estrutural_concreto": {
        14.0: {"sem_vao": "89464", "com_vao": "89464"},
        19.0: {"sem_vao": "89472", "com_vao": "89472"},
    },
    # Alvenaria de vedação — bloco de concreto celular / AAC (AF_05/2020)
    "celular": {
        15.0: {"sem_vao": "101155", "com_vao": "101155"},
        20.0: {"sem_vao": "101156", "com_vao": "101156"},
    },
    # Drywall — gesso acartonado, estrutura metálica (AF_07/2023_PS)
    "drywall": {
        7.3: {"sem_vao": "96358", "com_vao": "96359"},
        12.5: {"sem_vao": "96358", "com_vao": "96359"},
    },
}

DRYWALL_PEQUENA_COM_VAO = "104718"   # área < 6 m², com vão

SEM_COMPOSICAO = {
    "steel_frame": "light steel framing: sem composição SINAPI — preço por cotação de projeto",
    "wood_frame": "wood frame: sem composição SINAPI — preço por cotação de projeto",
}

# ---------------------------------------------------------------------------
# Função da parede. Não é sistema construtivo: é para que a parede serve.
# O motor lia toda IfcWall como vedação — um muro de arrimo (IfcWall com
# PredefinedType RETAININGWALL) recebia composição de alvenaria de bloco, que é
# um erro de 3 a 5x no preço, e comum em casa com terreno inclinado.
# ---------------------------------------------------------------------------
FUNCOES_NAO_ORCAVEIS = {
    "arrimo": ("muro de arrimo: exige concreto armado, fôrma, drenagem e "
               "impermeabilização — composição de alvenaria seria erro de ordem "
               "de grandeza. Orçar por projeto estrutural"),
    "cortina": ("parede de contenção/cortina: estrutura de contenção, não vedação. "
                "Orçar por projeto estrutural"),
    "cisalhamento": ("parede de cisalhamento (shear wall): concreto armado "
                     "estrutural, não alvenaria"),
}

FUNCAO_PADROES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("arrimo", ("retainingwall", "retaining", "arrimo", "muro de arrimo",
                "contencao", "contenção", "gravity wall")),
    ("cortina", ("cortina", "diaphragm", "contention", "sheet pile")),
    ("cisalhamento", ("shear", "cisalhamento")),
)

# ---------------------------------------------------------------------------
# Laje de pavimento. O IFC4 não tem classe de rodovia: o exportador modela a
# camada de pavimento como IfcSlab com ObjectType pavement|subgrade|subgradebed|
# core e PredefinedType None. O motor lia toda IfcSlab como laje de edifício e
# orçava rodovia como edificação — R$ 398.885,61 para uma cena de pavimento,
# com o gate aprovando.
# ---------------------------------------------------------------------------
TOKENS_PAVIMENTO = {"pavement", "subgrade", "subgradebed", "core", "course",
                    "road", "asphalt", "pavimento", "subleito", "leito",
                    # Medido no corpus: "bridge road - approach slab" e
                    # "road river bridge - bridge deck" só eram pegos porque a
                    # palavra "road" estava no nome. Sem ela — "bridge deck",
                    # "approach slab" — a laje de ponte virava laje de edificio.
                    "bridge", "approach", "abutment", "girder", "viaduct",
                    "culvert", "railway"}
# NÃO incluídos de propósito, por ambiguidade em edificação:
#   "deck"  — deck de madeira de área de lazer é laje de edificação;
#   "rail"  — guarda-corpo;
#   "pier"  — marina, e "pier" de ponte é pilar.


def classificar_laje(object_type: str = "", predefined_type: str = "",
                     nome: str = "") -> str:
    """'pavimento' quando a laje é camada de rodovia; 'laje' caso contrário."""
    for campo in (object_type, predefined_type, nome):
        n = _norm(campo)
        if not n:
            continue
        if set(n.split()) & TOKENS_PAVIMENTO:
            return "pavimento"
        if any(k in n for k in ("pavimento", "subleito", "asfalto")):
            return "pavimento"
    return "laje"

# ---------------------------------------------------------------------------
# Padrões por nome de material. Ordem = desempate em caso de empate de espessura.
# terceiro item: True quando o sistema é aproximação da composição SINAPI.
# ---------------------------------------------------------------------------
PADROES: tuple[tuple[str, tuple[str, ...], bool], ...] = (
    # ARMADILHA CONHECIDA: a chave "metal - stud" abaixo NUNCA casa.
    # `_norm` troca hífen por espaço, então "Metal - Stud Layer" vira
    # "metal   stud layer" e não contém "metal - stud" (com hífen).
    # Parece bug e é — mas consertar NÃO é neutro: `classificar` escolhe a
    # camada MAIS ESPESSA que casa um padrão, e um montante de 7-9 cm é mais
    # espesso que as placas de 1,25 cm. Habilitar a chave faria toda parede de
    # drywall virar `steel_frame`, que está em SEM_COMPOSICAO — ou seja,
    # recusaria orçamentos que hoje saem certos (Klassiqua: R$ 520.020,15).
    # Antes de habilitar, rodar os 3 modelos Klassiqua e comparar.
    ("drywall", ("gypsum", "drywall", "gesso acartonado", "plasterboard",
                 "metal - stud", "chapa de gesso", "montante",
                 # nomes reais do corpus novo: "Kipsplaat" (estoniano) e
                 # "gipsplaat"/"Kipsplaat - veekindel" (holandes, à prova d'água)
                 "kipsplaat", "gipsplaat",
                 # "placa de gesso" é o nome brasileiro; a chave existente era
                 # só "chapa de gesso". Medido: "Placa de Gesso" caía em
                 # desconhecido.
                 "placa de gesso"), False),
    ("steel_frame", ("light steel", "steel frame", "steel framing",
                     "perfil formado a frio", "cold formed"), False),
    ("wood_frame", ("wood frame", "wooden frame", "madeira estrutural"), False),
    ("celular", ("concreto celular", "cellular concrete", "bloco celular",
                 "aac", "sical", "ytong",
                 # estoniano: "kergplokk" = bloco leve (AAC)
                 "kergplokk"), False),
    ("estrutural_concreto", ("bloco estrutural", "structural masonry",
                             # nomes reais que ficavam de fora: o nome natural
                             # insere "de concreto" no meio e não casa a chave
                             # curta, caindo em bloco_concreto (vedação). Medido:
                             # "Bloco de Concreto Estrutural" -> bloco_concreto,
                             # R$ 141,46/m² no lugar de R$ 165,63/m² (-14,6%).
                             "bloco de concreto estrutural",
                             "bloco estrutural de concreto",
                             "structural concrete block"), False),
    # "alvenaria estrutural" sem dizer o bloco: no Brasil é bloco de concreto
    # na maioria dos casos, mas pode ser cerâmico — orça pela composição
    # estrutural e DECLARA a aproximação, em vez de recusar um sistema que o
    # projeto nomeia.
    ("estrutural_concreto", ("alvenaria estrutural",), True),
    # Parede de concreto moldada in loco: composição COMPOSTA (concretagem em m3
    # + fôrma em m2 + armação em kg), ver concreto.py. Antes de bloco_concreto
    # para "Concrete - Cast In Situ" não cair como bloco.
    ("concreto_moldado", ("cast in situ", "concrete - cast", "concreto moldado",
                          "concrete wall", "parede de concreto", "concrete cast",
                          # vocabulário controlado de biblioteca IFC4: o nome mais
                          # explícito possível ("concrete_reinforced_in-situ")
                          # caía em desconhecido porque a chave era "cast in situ"
                          # e a string normalizada é "concrete reinforced in situ".
                          "in situ"), False),
    ("bloco_concreto", ("concrete block", "bloco de concreto", "bloco vazado",
                        "masonry - concrete", "betonblock"), False),
    # bloco de concreto leve (Leichtbeton) e silicato de cálcio (Kalksandstein):
    # execução em bloco, mas não são o bloco vazado de concreto do SINAPI —
    # orça pela composição equivalente e DECLARA a aproximação.
    ("bloco_concreto", ("leichtbeton", "kalksandstein", "calcium silicate",
                        "silicato de cálcio", "silicate",
                        # "sand-lime" é o nome inglês do Kalksandstein/silicato:
                        # aparecia como "stone_sand-lime" na amostra e caía em
                        # desconhecido.
                        "sand lime",
                        # holandês: "kalkzandsteen" (o mesmo silicato de cálcio).
                        # "Silka" é a marca: "Silka Kalkzandsteen CS20".
                        "kalkzandsteen", "silka"), True),
    ("ceramico", ("ceramic", "cerâmico", "bloco ceramico", "tijolo", "brick"), False),
)

# Nome do tipo de parede (IfcWallType/ObjectType) como fallback quando o
# elemento não declara material — comum em ArchiCAD e em modelo sem Qto.
FALLBACK_TIPO: tuple[tuple[str, tuple[str, ...], bool], ...] = (
    ("drywall", ("drywall", "gesso", "gypsum", "plaster",
                 "kipsplaat", "gipsplaat"), True),
    # Ordem importa: bloco tem que ser testado ANTES de "concrete"/"beton",
    # senão "Concrete Block" viraria parede de concreto.
    ("bloco_concreto", ("calciumsilicate", "calcium silicate", "silicato",
                        "concrete block", "bloco de concreto", "betonblock",
                        "leichtbeton", "kalksandstein",
                        # holandês: "kalkzandsteen"; "Silka" é a marca
                        "kalkzandsteen", "silka",
                        # CMU = Concrete Masonry Unit: bloco de concreto, sigla
                        # padrão em projeto americano. Aparecia como
                        # "Basic Wall:Party Wall - CMU Residential Unit" e caía
                        # em desconhecido.
                        "cmu"), True),
    # "concrete"/"beton" sozinhos NÃO são bloco. Medido no corpus novo:
    # "CL_28_beton_214mm_(C20/25)" saía como bloco de 19 cm (R$ 139,94/m²)
    # sendo parede de concreto (R$ 172,42/m²) — 18,8% abaixo.
    ("concreto_moldado", ("concrete", "beton", "raudbetoon", "in situ"), False),
    ("ceramico", ("ceramic", "cerâmico", "brick", "tijolo", "masonry",
                  # holandês: "metselwerk" / "Schoonmetselwerk" = alvenaria de
                  # tijolo à vista
                  "metselwerk"), True),
)


@dataclass
class Decisao:
    sistema: str
    codigo: str | None
    motivo: str
    material: str = ""
    aproximado: bool = False
    avisos: list[str] = field(default_factory=list)
    composta: bool = False          # receita de várias composições (concreto)

    @property
    def orcavel(self) -> bool:
        return self.codigo is not None


def _norm(nome: str) -> str:
    return (nome or "").lower().replace("_", " ").replace("-", " ")


def classificar(materiais: list[tuple[str, float]]) -> tuple[str, str, bool]:
    """Decide o sistema pela camada de maior espessura que casa um padrão.

    materiais: [(nome, espessura_cm)]. Decidir pela camada mais espessa é o que
    separa "alvenaria com placa de gesso colada" (alvenaria) de "drywall com lã
    mineral" (drywall) — sem isso, a ordem da lista decidiria o sistema.
    """
    candidatos: list[tuple[float, int, str, str, bool]] = []
    for nome, esp in materiais:
        n = _norm(nome)
        for ordem, (sistema, chaves, aprox) in enumerate(PADROES):
            if any(k in n for k in chaves):
                candidatos.append((esp or 0.0, -ordem, sistema, nome, aprox))
                break
    if not candidatos:
        return "desconhecido", "", False
    candidatos.sort(reverse=True)
    _, _, sistema, nome, aprox = candidatos[0]
    return sistema, nome, aprox


def classificar_por_tipo(nome_tipo: str) -> tuple[str, bool]:
    n = _norm(nome_tipo)
    for sistema, chaves, aprox in FALLBACK_TIPO:
        if any(k in n for k in chaves):
            return sistema, aprox
    return "desconhecido", False


def _codigo(sistema: str, esp: float | None, tem_vao: bool,
            area: float | None) -> tuple[str | None, str]:
    tabela = COMPOSICOES[sistema]
    if not esp:
        return None, "espessura desconhecida: sem como escolher a composição"
    alvo = min(tabela, key=lambda e: abs(e - esp))
    if abs(alvo - esp) > 4.0:
        return None, (f"espessura {esp:.1f} cm fora da faixa tabelada "
                      f"(mais próxima: {alvo:.1f} cm)")
    cod = tabela[alvo]["com_vao" if tem_vao else "sem_vao"]
    if sistema == "drywall" and tem_vao and area and area < 6.0:
        cod = DRYWALL_PEQUENA_COM_VAO
    return cod, f"composição {cod}, espessura {alvo:.1f} cm"


def classificar_funcao(predefined_type: str, nome_tipo: str = "",
                       nome_parede: str = "") -> str:
    """Função da parede: 'vedacao', 'arrimo', 'cortina', 'cisalhamento'.

    Lê o PredefinedType (IFC4 traz RETAININGWALL, SHEAR, PARTITIONING) e, quando
    ele é None — metade dos exports reais —, o nome do tipo e da parede.
    """
    campos = [_norm(predefined_type), _norm(nome_tipo), _norm(nome_parede)]
    for funcao, chaves in FUNCAO_PADROES:
        for campo in campos:
            if campo and any(k in campo for k in chaves):
                return funcao
    return "vedacao"


def decidir(materiais: list[tuple[str, float]], espessura_cm: float | None,
            tem_vao: bool = False, area_m2: float | None = None,
            nome_tipo: str = "", funcao: str = "vedacao") -> Decisao:
    """Fonte da verdade do módulo: sistema -> composição, ou recusa declarada."""
    if funcao in FUNCOES_NAO_ORCAVEIS:
        return Decisao(funcao, None, FUNCOES_NAO_ORCAVEIS[funcao],
                       f"(função: {funcao})")

    sistema, material, aprox = classificar(materiais)
    avisos: list[str] = []

    if sistema == "desconhecido" and nome_tipo:
        sistema, aprox = classificar_por_tipo(nome_tipo)
        if sistema != "desconhecido":
            material = f"(inferido do tipo de parede: {nome_tipo})"
            avisos.append("material não declarado no elemento: sistema inferido do "
                          f"nome do tipo '{nome_tipo}'")

    if sistema == "desconhecido":
        return Decisao("desconhecido", None,
                       "material não reconhecido: recusar em vez de assumir bloco cerâmico",
                       material, False, avisos)

    if sistema in SEM_COMPOSICAO:
        return Decisao(sistema, None, SEM_COMPOSICAO[sistema], material, False, avisos)

    if sistema == "concreto_moldado":
        return Decisao(sistema, "COMPOSTA",
                       "parede de concreto moldada in loco: composição composta "
                       "(concretagem em m3 + fôrma em m2 + armação em kg)",
                       material, False, avisos, composta=True)

    cod, motivo = _codigo(sistema, espessura_cm, tem_vao, area_m2)
    if aprox:
        avisos.append(f"sistema '{sistema}' aproximado: '{material}' não é bloco de "
                      "concreto vazado do SINAPI — preço pela composição equivalente")
    return Decisao(sistema, cod, motivo, material, aprox, avisos)
