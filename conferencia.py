"""
conferencia.py — o que o motor faz quando ninguém está olhando.

O risco não é o IFC vir incompleto: é o IFC vir incompleto e o orçamento sair
bonito. Um total de R$ 123 mil para uma casa de três pavimentos sem uma laje
não parece errado na tela — parece caro ou barato, e alguém manda para o
cliente. Este módulo existe para que a decisão de "posso fechar preço com isso"
seja do motor, e não de quem leu o relatório com atenção.

Cada conferência devolve:

    nivel    BLOQUEIA  não há como fechar preço com essa informação faltando
             ALERTA    fecha, mas com pendência escrita no relatório
             OK        nada a declarar

Regra de ouro: **falta de dado nunca vira zero.** Vira BLOQUEIA ou vira
pendência declarada, com o nome do que falta e o que fazer.

Uso:
    python conferencia.py VIVIENDA.ifc            # relatório, exit 0/2
    python conferencia.py VIVIENDA.ifc --json     # para o serviço web
"""
from __future__ import annotations

import json
import re
import sys
from collections import defaultdict

import ifcopenshell
import ifcopenshell.geom

BLOQUEIA, ALERTA, OK = "BLOQUEIA", "ALERTA", "OK"
ORDEM = {BLOQUEIA: 0, ALERTA: 1, OK: 2}

ESTRUTURA = ("IfcSlab", "IfcBeam", "IfcColumn")
FINOS_CM = 5.0          # parede mais fina que isso é acabamento
AREA_MIN_RATIO = 0.30   # m2 de parede por m2 de piso: menos que isso é suspeito
AREA_MAX_RATIO = 8.00

# Espessura declarada no NOME do tipo, em mm: "Foundation - Concrete (417mm)",
# "CL_28_kalkzandsteen_300mm", "Spouwmuur_270mm_100_70_100". Regras que
# vieram de nomes reais:
#   - o número não pode vir depois de ponto ou vírgula: "12,5mm" e "12.5mm" são
#     acabamento, não parede;
#   - não pode terminar em letra: "(92mm Stud)" é o montante, não a parede.
ESPESSURA_NO_NOME = re.compile(r"(?<![.,\d])(\d{2,4})\s*mm(?!\s*[a-z])", re.I)


def espessura_declarada_no_nome(*nomes: str | None) -> int | None:
    """mm escritos no nome do tipo, ou None. Não é fonte de medida — é conferência."""
    for nome in nomes:
        achado = ESPESSURA_NO_NOME.search(nome or "")
        if achado:
            return int(achado.group(1))
    return None


def _achado(nivel: str, codigo: str, achado: str, porque: str, acao: str) -> dict:
    return {"nivel": nivel, "codigo": codigo, "achado": achado,
            "porque": porque, "acao": acao}


def _qto(el, chave: str):
    for rel in getattr(el, "IsDefinedBy", []) or []:
        q = getattr(rel, "RelatingPropertyDefinition", None)
        if q is None or not q.is_a("IfcElementQuantity"):
            continue
        for x in q.Quantities:
            if (x.Name or "") == chave:
                for attr in ("VolumeValue", "AreaValue", "LengthValue", "CountValue"):
                    v = getattr(x, attr, None)
                    if v is not None:
                        return float(v)
    return None


def _nivel_da_parede(m, parede):
    for rel in getattr(parede, "ContainedInStructure", []) or []:
        s = getattr(rel, "RelatingStructure", None)
        if s is not None and s.is_a("IfcBuildingStorey"):
            return s
    return None


def _pe_direito_nivel(m) -> dict:
    """Elevação de cada pavimento e a altura livre até o de cima."""
    niveis = sorted([n for n in m.by_type("IfcBuildingStorey")
                     if n.Elevation is not None], key=lambda n: n.Elevation)
    alturas = {}
    for i, n in enumerate(niveis):
        if i + 1 < len(niveis):
            alturas[n.GlobalId] = niveis[i + 1].Elevation - n.Elevation
    return alturas


_ESCALA_GEOM = 1.0


def _tipos(m, *nomes) -> list:
    """
    by_type tolerante a schema antigo.

    IFC2X3 nao tem IfcPipeSegment, IfcPipeFitting nem IfcDuctSegment: by_type
    levanta RuntimeError, e o modelo inteiro deixava de ser conferido — a
    VIVIENDA (IFC2X3) morria com excecao em vez de dar relatorio.
    """
    achados = []
    for nome in nomes:
        try:
            achados.extend(m.by_type(nome))
        except RuntimeError:          # entidade nao existe neste schema
            continue
    return achados


TERMINADOR = "END-ISO-10303-21"


def _integridade(caminho: str) -> tuple[bool, str]:
    """O arquivo termina como um IFC tem que terminar?

    O ifcopenshell aceita arquivo truncado sem reclamar: o parser para onde o
    texto acaba e devolve um modelo menor. Para o gate isso fica
    indistinguivel de um edificio mais simples, e a truncagem desaparece.

    Medido em `casa_vaos.ifc` cortado na metade (6.182 de 12.364 bytes):
    4 paredes, 0 portas, 0 vaos, 0 BLOQUEIA, R$ 19.900,94 — contra
    R$ 43.573,23 do arquivo inteiro. O terminador ISO-10303-21 e o unico
    sinal barato de que o arquivo chegou completo.
    """
    try:
        with open(caminho, "rb") as f:
            f.seek(0, 2)
            total = f.tell()
            if total == 0:
                return False, "arquivo vazio (0 byte)"
            f.seek(max(0, total - 8192))
            rabo = f.read().decode("latin-1", "replace")
    except FileNotFoundError:
        return False, f"arquivo nao encontrado: {caminho}"
    except OSError as e:
        return False, f"nao foi possivel ler o arquivo: {type(e).__name__}: {e}"
    if TERMINADOR not in rabo:
        return False, (f"o arquivo nao termina em '{TERMINADOR};' — "
                       f"chegou truncado ou corrompido")
    return True, ""


def _recusa_arquivo(caminho: str, codigo: str, achado: str,
                    porque: str, acao: str) -> dict:
    """Resultado de gate para arquivo que nem entra na medicao."""
    return {
        "arquivo": caminho,
        "contagem": {"paredes": 0, "lajes": 0, "pilares": 0, "vigas": 0,
                     "portas": 0, "janelas": 0, "vaos": 0, "niveis": 0,
                     "IfcElementQuantity": 0},
        "bloqueia": 1, "alerta": 0,
        "achados": [_achado(BLOQUEIA, codigo, achado, porque, acao)],
    }


def conferir(caminho: str) -> dict:
    global _ESCALA_GEOM
    from unidades import escala_do_ifc

    # -1. o arquivo existe, chegou inteiro e abre? -------------------------
    # Antes de medir qualquer coisa: um arquivo cortado produz menos
    # elementos, e menos elementos e exatamente o que um edificio mais
    # simples tambem produz. Sem esta trava o gate aprova os dois.
    integro, motivo = _integridade(caminho)
    if not integro:
        return _recusa_arquivo(
            caminho, "ARQUIVO_INCOMPLETO", motivo,
            "um IFC cortado no meio e lido pelo ifcopenshell sem erro — o "
            "parser para onde o texto acaba e devolve um modelo menor. O gate "
            "passa a ver um edificio mais simples, nao um arquivo quebrado, e "
            "aprova. Metade de casa_vaos.ifc dava 0 BLOQUEIA, 0 portas, "
            "0 vaos e R$ 19.900,94 contra R$ 43.573,23 do arquivo inteiro.",
            "baixar ou copiar o arquivo de novo e conferir se o export "
            "terminou (o arquivo tem que terminar em END-ISO-10303-21;)")
    try:
        m = ifcopenshell.open(caminho)
    except Exception as e:                                  # noqa: BLE001
        return _recusa_arquivo(
            caminho, "ARQUIVO_ILEGIVEL", f"{type(e).__name__}: {e}",
            "o arquivo nao abre como IFC. Qualquer numero tirado dele seria "
            "inventado, e o gate nao consegue dizer o que falta dentro de um "
            "arquivo que ele nao consegue ler.",
            "refazer o export e conferir o schema declarado no cabecalho")
    _ESCALA_GEOM = escala_do_ifc(m)[0]
    _cache_med.clear()
    achados: list[dict] = []

    paredes = list(m.by_type("IfcWall"))
    lajes = list(m.by_type("IfcSlab"))
    pilares = list(m.by_type("IfcColumn"))
    vigas = list(m.by_type("IfcBeam"))
    portas = list(m.by_type("IfcDoor"))
    janelas = list(m.by_type("IfcWindow"))
    vaos = list(m.by_type("IfcOpeningElement"))
    niveis = list(m.by_type("IfcBuildingStorey"))
    qtd_qto = len(m.by_type("IfcElementQuantity"))

    # 0. nada do que o orcamento mede esta no arquivo -----------------------
    # Modelo de instalacao (hidraulica, eletrica, HVAC) nao tem parede nem
    # estrutura: sem esta trava, ele passaria com 0 paredes e o orcamento
    # sairia R$ 0,00 sem ninguem perceber.
    tubos = _tipos(m, "IfcPipeSegment", "IfcFlowSegment")
    conexoes = _tipos(m, "IfcPipeFitting", "IfcValve", "IfcDuctSegment",
                      "IfcFlowFitting")
    # IfcSanitaryTerminal e IfcWasteTerminal SAO subtipos de IfcFlowTerminal:
    # somar os tres conta o mesmo aparelho duas ou tres vezes.
    aparelhos = _tipos(m, "IfcFlowTerminal", "IfcTank")
    if not (paredes or lajes or pilares or vigas):
        if tubos or conexoes or aparelhos:
            achados.append(_achado(
                BLOQUEIA, "SO_INSTALACOES",
                f"{len(tubos)} trecho(s) de tubo, {len(conexoes)} conexao/valvula e "
                f"{len(aparelhos)} aparelho(s) — e nenhuma parede, laje, pilar ou viga",
                "e um modelo de instalacao hidrossanitaria. O motor mede alvenaria, "
                "concreto, forma, aco, vergas e acabamentos; nao existe composicao de "
                "tubo, conexao ou aparelho sanitario nele. Orcar assim daria R$ 0,00 "
                "com cara de orcamento fechado.",
                "medir a tubulacao a parte (metro por diametro e numero de conexoes) "
                "e orcar alvenaria/estrutura pelos modelos ARQ e EST"))
        else:
            achados.append(_achado(
                BLOQUEIA, "NADA_ORCAVEL",
                "nenhuma parede, laje, pilar ou viga no arquivo",
                "o orcamento inteiro sai destes elementos. Sem eles o total e "
                "R$ 0,00 e nada no relatorio denuncia o vazio.",
                "conferir se o export saiu do modelo certo e com os elementos "
                "arquitetonicos/estruturais ligados"))
        return {
            "arquivo": caminho,
            "contagem": {"paredes": len(paredes), "lajes": len(lajes),
                         "pilares": len(pilares), "vigas": len(vigas),
                         "portas": len(portas), "janelas": len(janelas),
                         "vaos": len(vaos), "niveis": len(niveis),
                         "IfcElementQuantity": qtd_qto},
            "bloqueia": 1, "alerta": 0, "achados": achados,
        }

    # 1. nenhuma quantidade no arquivo -------------------------------------
    if qtd_qto == 0:
        achados.append(_achado(
            ALERTA, "SEM_QTO",
            "o arquivo nao tem nenhuma IfcQuantity",
            "o exportador nao gravou nenhuma quantidade. Tudo vai ser medido "
            "pela geometria, o que funciona, mas nao e o que o autor declarou "
            "no modelo.",
            "aceitar a medicao do motor e dizer isso no relatorio"))

    # 1b. parede sem corpo e sem quantidade: não há o que medir -------------
    # Medido no corpus novo (11 modelos YTONG): 30 paredes, todas com
    # representação APENAS "Axis" — uma curva de 2 pontos, sem área — e nenhuma
    # IfcQuantity. O gate dizia "pode orçar" e o orçamento respondia "não tem
    # quantitativo aproveitável". Gate verde com preço impossível é a mesma
    # falha que ele existe para impedir, na direção contrária.
    if paredes:
        sem_corpo = 0
        for p in paredes:
            rep = getattr(p, "Representation", None)
            ids = {r.RepresentationIdentifier for r in rep.Representations} if rep else set()
            if not ({"Body", "Facetation"} & ids):
                sem_corpo += 1
        if sem_corpo == len(paredes) and qtd_qto == 0:
            achados.append(_achado(
                BLOQUEIA, "PAREDE_SEM_GEOMETRIA",
                f"{sem_corpo} de {len(paredes)} paredes sem representação de "
                f"corpo (só Axis) e nenhuma IfcQuantity no arquivo",
                "a representacao 'Axis' e uma curva de dois pontos: nao tem "
                "area. Sem Body e sem quantidade declarada nao existe medida "
                "possivel — o orcamento sairia R$ 0,00 ou seria inventado.",
                "reexportar o modelo com a representacao de corpo (Body) "
                "ligada, ou com os quantitativos (IfcElementQuantity)"))

    # 2. estrutura presente e nenhum volume --------------------------------
    est = lajes + pilares + vigas
    com_volume = [e for e in est if any(_qto(e, k) for k in
                   ("NetVolume", "GrossVolume", "NetVolume", "GrossVolume"))]
    if est and not com_volume:
        achados.append(_achado(
            BLOQUEIA, "ESTRUTURA_SEM_VOLUME",
            f"{len(est)} elemento(s) de concreto "
            f"({len(lajes)} lajes, {len(pilares)} pilares, {len(vigas)} vigas) "
            f"sem volume declarado",
            "concreto, forma e aco saem do volume. Sem ele a estrutura custa "
            "R$ 0,00 e o total fecha como se estivesse completo.",
            "exportar com quantidades ou medir o volume pela geometria"))

    # 2b. cobertura: IfcSlab ROOF nao entra no concreto ---------------------
    telhados = [s for s in lajes if getattr(s, "PredefinedType", None) == "ROOF"]
    if telhados:
        achados.append(_achado(
            ALERTA, "COBERTURA_SEM_COMPOSICAO",
            f"{len(telhados)} laje(s) com PredefinedType ROOF "
            f"({len(lajes)} IfcSlab no total)",
            "telhado vem como IfcSlab e seria precificado como concreto armado. "
            "A composicao de telha e da estrutura de cobertura, que o motor nao "
            "tem mapeada.",
            "orcar a cobertura a parte, com composicao de telha e madeira"))

    # 2c. laje de pavimento: rodovia nao e edificacao ------------------------
    # IFC4 nao tem classe de rodovia: o exportador modela a camada de pavimento
    # como IfcSlab com ObjectType pavement|subgrade|subgradebed|core e
    # PredefinedType None. Sem esta trava a rodovia era orcada como edificacao
    # (concreto + forma de madeira + aco CA-50) e o gate aprovava: R$ 398.885,61.
    from sistemas import classificar_laje
    pavimento = [s for s in lajes
                 if classificar_laje(getattr(s, "ObjectType", "") or "",
                                     getattr(s, "PredefinedType", "") or "",
                                     getattr(s, "Name", "") or "") == "pavimento"]
    if pavimento:
        achados.append(_achado(
            BLOQUEIA, "LAJE_DE_PAVIMENTO",
            f"{len(pavimento)} laje(s) com ObjectType de pavimento "
            f"({len(lajes)} IfcSlab no total)",
            "IFC4 nao tem classe de rodovia: a camada de pavimento vem como "
            "IfcSlab e seria precificada como laje de edificio — concreto, forma "
            "e aco de estrutura aplicados a uma rodovia.",
            "este modelo nao e de edificacao: orcar por orcamento rodoviario "
            "(SICRO), nao por SINAPI de edificacao"))

    # 2d. volume declarado que nao fecha com area x espessura ----------------
    # O IFC declara a unidade de comprimento e a de area, nunca a de volume. O
    # Revit grava volume em litros (laje de 146,199 m2 com 470 mm -> 68713,56),
    # e lido como m3 isso vira R$ 165 milhoes numa casa. extrator.py converte
    # quando a potencia de dez fecha; o que sobra e volume que nao fecha de
    # jeito nenhum, e isso tem de parar aqui.
    from extrator import (_candidatos_de_volume, _coerir_volume,
                          _qto as _psets_do_elemento)
    suspeitos = []
    for _tipo in ("IfcSlab", "IfcColumn", "IfcBeam", "IfcWall", "IfcFooting",
                  "IfcPile", "IfcMember"):
        try:
            _elementos = m.by_type(_tipo)
        except RuntimeError:
            continue
        for _el in _elementos:
            _q = _psets_do_elemento(_el)
            _v = _q.get("NetVolume") or _q.get("GrossVolume")
            if not _v:
                continue
            _cands = _candidatos_de_volume(_q, _ESCALA_GEOM)
            if not _cands:
                continue
            _v2, _ = _coerir_volume(float(_v), _q, _tipo, _ESCALA_GEOM)
            # Só o excesso bloqueia: volume que implica espessura maior que
            # 2 m é impossível. Volume pequeno demais pode ser peça fina.
            if all(_v2 / ref > hi for ref, (lo, hi) in _cands):
                _ref, (_lo, _hi) = _cands[0]
                suspeitos.append(
                    f"{(_el.Name or _el.GlobalId[:8])[:38]} "
                    f"(volume {_v2:.2f} m3 / {_ref:.2f} = {_v2 / _ref:.2f}, "
                    f"fora de {_lo}–{_hi} em todas as reguas)")
    if suspeitos:
        achados.append(_achado(
            BLOQUEIA, "VOLUME_IMPLAUSIVEL",
            f"{len(suspeitos)} elemento(s) com volume declarado incompativel "
            f"com a propria area e espessura",
            "volume e a base do concreto, da forma e do aco. Volume que nao "
            "fecha com a geometria do elemento produz um total errado com cara "
            "de certo — o pior defeito possivel neste motor. Ex.: "
            + "; ".join(suspeitos[:3]),
            "exportar o modelo com quantidades conferidas, ou medir o volume "
            "pela geometria (estrutura_geom.py) e declarar a substituicao"))

    # 3. portas/janelas existem e o modelo nao abre vao ---------------------
    if portas + janelas and not vaos:
        achados.append(_achado(
            BLOQUEIA, "SEM_VOES",
            f"{len(portas)} porta(s) e {len(janelas)} janela(s) sem "
            f"nenhum IfcOpeningElement",
            "sem vao, a parede e orcada cheia: sobra alvenaria onde ha porta, "
            "e verga e contraverga nao aparecem.",
            "ligar as aberturas as paredes no Revit antes de exportar"))

    # 4. porta/janela existe mas nao preenche vao --------------------------
    soltos = [d for d in portas + janelas if not getattr(d, "FillsVoids", None)]
    if soltos and vaos:
        achados.append(_achado(
            ALERTA, "VAO_SEM_LIGACAO",
            f"{len(soltos)} de {len(portas) + len(janelas)} portas/janelas nao "
            f"preenchem vao nenhum",
            "o elemento esta no modelo, mas a parede nao sabe que ele existe: "
            "o vao pode estar certo por geometria e errado por relacao.",
            "conferir se o vao medido corresponde a porta desenhada"))

    # 5. parede de acabamento em excesso -----------------------------------
    finas = [p for p in paredes if _espessura(p) is not None
             and _espessura(p) < FINOS_CM / 100]
    if paredes and len(finas) / len(paredes) > 0.40:
        achados.append(_achado(
            BLOQUEIA, "MODELO_DE_ACABAMENTO",
            f"{len(finas)} de {len(paredes)} paredes tem menos de {FINOS_CM:.0f} cm",
            "mais de 40% do modelo e revestimento modelado como parede. Orcar "
            "isso como alvenaria vende reboco como parede.",
            "revisar o que e parede e o que e camada antes de orcar"))

    # 5b. espessura escrita no nome do tipo contra a espessura medida ------
    # O nome do tipo é texto livre: "(417mm)" não entra em conta nenhuma. Mas
    # quando ele diverge da geometria, uma das duas está errada — e a família
    # copiada de outro projeto é o caso comum. Medido no Duplex: nome 417 mm,
    # geometria 417,0 mm, delta 0,0 mm (concordam).
    divergentes = []
    for p in paredes:
        nomes = [getattr(p, "ObjectType", "") or ""]
        for rel in getattr(p, "IsTypedBy", []) or []:
            tipo = getattr(rel, "RelatingType", None)
            if tipo is not None:
                nomes.append(getattr(tipo, "Name", "") or "")
        declarado = espessura_declarada_no_nome(*nomes)
        if not declarado:
            continue
        esp = _espessura(p)                       # metros
        if not esp:
            continue
        medido = esp * 1000.0                     # mm
        if abs(medido - declarado) > max(2.0, 0.05 * declarado):
            divergentes.append((getattr(p, "Name", "?") or "?", declarado, medido))
    if divergentes:
        nome_p, declarado, medido = divergentes[0]
        achados.append(_achado(
            ALERTA, "ESPESSURA_DIVERGE_DO_NOME",
            f"{len(divergentes)} parede(s) com a espessura do nome do tipo "
            f"diferente da medida (ex.: {nome_p!r} diz {declarado} mm, "
            f"medido {medido:.0f} mm)",
            "o nome do tipo veio de outra familia ou de outro projeto. A medida "
            "sai da geometria; o nome e texto livre e nao entra em conta. Quem "
            "le o nome, porem, fecha preco com a espessura errada.",
            "confirmar no projeto qual das duas vale e corrigir o nome do tipo"))

    # 6. edificio de varios pavimentos sem laje ----------------------------
    if len(niveis) >= 3 and not lajes:
        # predio de 3+ pavimentos sem uma unica laje nao e casa sem laje: e
        # export que perdeu a estrutura. Tratar como alerta deixava o total
        # IDENTICO ao de antes (R$ 123.645,91) com o arquivo pior.
        achados.append(_achado(
            BLOQUEIA, "PAVIMENTOS_SEM_LAJE",
            f"{len(niveis)} pavimentos e nenhuma laje no modelo",
            "pode ser exportacao parcial ou laje modelada como outro tipo. "
            "Casa de dois pavimentos sem laje nao existe.",
            "confirmar se a laje ficou fora do export"))

    # 7. parede que atravessa o pe-direito ---------------------------------
    alturas = _pe_direito_nivel(m)
    altas = []
    for p in paredes:
        n = _nivel_da_parede(m, p)
        if n is None or n.GlobalId not in alturas:
            continue
        h = _altura(p)
        pe = alturas[n.GlobalId]
        # nivel colado no de cima (patamar, patamar de garagem) nao define
        # pe-direito: nele a razao nao diz nada. E parede residencial nao passa
        # de ~3,5 m — acima disso e parede corrida de dois pavimentos.
        if not h or pe < 2.20:
            continue
        if h > max(3.60, pe + 0.60):
            altas.append((p.Name or p.GlobalId[:8], round(h, 2),
                          round(alturas[n.GlobalId], 2)))
    if altas:
        nome, h, nd = altas[0]
        achados.append(_achado(
            ALERTA, "PAREDE_TRAVESSA_PAVIMENTO",
            f"{len(altas)} parede(s) mais altas que o pe-direito do nivel "
            f"(ex.: {nome}, {h} m em nivel de {nd} m)",
            "parede corrida de dois pavimentos tem fiada continua e verga de "
            "vao do andar de cima apoiada no vazio.",
            "fatiar por nivel antes de gerar o plano de fiadas"))

    # 8. parede fora de pavimento ------------------------------------------
    soltas = [p for p in paredes if _nivel_da_parede(m, p) is None]
    if soltas:
        achados.append(_achado(
            ALERTA, "PAREDE_FORA_DE_PAVIMENTO",
            f"{len(soltas)} parede(s) sem IfcRelContainedInSpatialStructure",
            "parede sem nivel nao entra em pe-direito, nao entra em elevacao e "
            "some de qualquer relatorio por pavimento.",
            "conferir no Revit se essas paredes estao no nivel certo"))

    # 9. razao area de parede / area de piso --------------------------------
    area_piso = sum(_area_planta(l) for l in lajes)
    area_parede = sum(_area_parede_geom(p) for p in paredes)
    if area_piso > 1 and area_parede > 0:
        ratio = area_parede / area_piso
        if ratio < AREA_MIN_RATIO or ratio > AREA_MAX_RATIO:
            achados.append(_achado(
                ALERTA, "AREA_IMPLAUSIVEL",
                f"{area_parede:.0f} m2 de parede para {area_piso:.0f} m2 de "
                f"piso (razao {ratio:.2f})",
                f"a faixa util fica entre {AREA_MIN_RATIO} e {AREA_MAX_RATIO}. "
                "Fora dela, ou faltou parede no modelo ou a laje nao e piso.",
                "conferir as duas areas antes de fechar o preco"))

    # 10. sem tipo de parede -----------------------------------------------
    sem_tipo = [p for p in paredes if not _tem_material(p)]
    if sem_tipo:
        achados.append(_achado(
            ALERTA, "PAREDE_SEM_TIPO",
            f"{len(sem_tipo)} de {len(paredes)} paredes sem "
            f"IfcMaterialLayerSet",
            "espessura sai da geometria e o bloco e presumido: 9, 14 ou 19 cm "
            "mudam a quantidade de bloco por metro quadrado.",
            "informar a espessura na ficha do orcamento"))

    if not achados:
        achados.append(_achado(OK, "NADA_A_DECLARAR",
                               "nenhuma inconsistencia encontrada",
                               "o arquivo traz o que o motor precisa.",
                               "seguir para o orcamento"))

    achados.sort(key=lambda a: ORDEM[a["nivel"]])
    return {
        "arquivo": caminho,
        "contagem": {"paredes": len(paredes), "lajes": len(lajes),
                     "pilares": len(pilares), "vigas": len(vigas),
                     "portas": len(portas), "janelas": len(janelas),
                     "vaos": len(vaos), "niveis": len(niveis),
                     "IfcElementQuantity": qtd_qto},
        "bloqueia": sum(1 for a in achados if a["nivel"] == BLOQUEIA),
        "alerta": sum(1 for a in achados if a["nivel"] == ALERTA),
        "achados": achados,
    }


# ---------------------------------------------------------------- medidas
_cache_esp: dict[str, float | None] = {}


def _espessura(p) -> float | None:
    """Espessura em metros, do material ou da geometria."""
    if p.GlobalId in _cache_esp:
        return _cache_esp[p.GlobalId]
    v = None
    for rel in getattr(p, "HasAssociations", []) or []:
        mat = getattr(rel, "RelatingMaterial", None)
        if mat is None:
            continue
        if mat.is_a("IfcMaterialLayerSetUsage"):
            mat = mat.ForLayerSet
        if mat is not None and mat.is_a("IfcMaterialLayerSet"):
            camadas = [c.LayerThickness for c in mat.MaterialLayers
                       if c.LayerThickness]
            if camadas:
                v = sum(camadas) / 1000.0 if max(camadas) > 5 else sum(camadas)
                break
    if v is None:
        med = _geom(p)
        v = med["espessura"] if med else None
    _cache_esp[p.GlobalId] = v
    return v


_cache_med: dict[str, dict] = {}


def _geom(p) -> dict:
    """Medida da parede, calculada uma vez por elemento."""
    if p.GlobalId in _cache_med:
        return _cache_med[p.GlobalId]
    from geometria import retangulo_da_parede
    try:
        cfg = ifcopenshell.geom.settings()
        cfg.set("use-world-coords", True)
        # Body, nao Axis: a representacao "Axis" e uma curva de 2 pontos e
        # create_shape nela devolve geometria sem area.
        rep = None
        if p.Representation:
            for r in p.Representation.Representations:
                if r.RepresentationIdentifier in ("Body", "Facetation"):
                    rep = r
                    break
        # o Shape precisa continuar vivo durante a leitura: em temporario, o
        # buffer e coletado e verts volta vazio (parede medida = 0,0 m2).
        shp = ifcopenshell.geom.create_shape(cfg, p, repr=rep) if rep is not None else None
        import numpy as np
        if shp is None:
            med = {}
        else:
            a = np.array(shp.geometry.verts, dtype=float).reshape(-1, 3)
            med = retangulo_da_parede(a, _ESCALA_GEOM)
    except Exception:                                   # noqa: BLE001
        med = {}
    _cache_med[p.GlobalId] = med
    return med


def _altura(p) -> float | None:
    med = _geom(p)
    return med.get("altura")


def _area_parede_geom(p) -> float:
    med = _geom(p)
    return (med.get("comprimento", 0) or 0) * (med.get("altura", 0) or 0)


def _area_planta(laje) -> float:
    """Área da laje pela projeção em planta (bbox do plano)."""
    try:
        cfg = ifcopenshell.geom.settings()
        cfg.set("use-world-coords", True)
        shp = ifcopenshell.geom.create_shape(cfg, laje)   # Shape vivo
        import numpy as np
        a = np.array(shp.geometry.verts, dtype=float).reshape(-1, 3)
        return float((a[:, 0].max() - a[:, 0].min()) *
                     (a[:, 1].max() - a[:, 1].min()))
    except Exception:                                   # noqa: BLE001
        return 0.0


def _tem_material(p) -> bool:
    for rel in getattr(p, "HasAssociations", []) or []:
        mat = getattr(rel, "RelatingMaterial", None)
        if mat is not None and mat.is_a() in (
                "IfcMaterialLayerSet", "IfcMaterialLayerSetUsage",
                "IfcMaterial", "IfcMaterialProfileSetUsage"):
            return True
    return False


# ---------------------------------------------------------------- relatorio
def relatorio(r: dict) -> str:
    c = r["contagem"]
    L = []
    A = L.append
    A("=" * 74)
    A(f"CONFERENCIA  {r['arquivo']}")
    A("=" * 74)
    A(f"  {c['paredes']} paredes | {c['lajes']} lajes | {c['pilares']} pilares | "
      f"{c['vigas']} vigas")
    A(f"  {c['portas']} portas | {c['janelas']} janelas | {c['vaos']} vaos | "
      f"{c['niveis']} niveis | {c['IfcElementQuantity']} IfcElementQuantity")
    A("")
    A(f"  {r['bloqueia']} BLOQUEIA  ·  {r['alerta']} ALERTA")
    A("")

    for a in r["achados"]:
        if a["nivel"] == OK:
            A(f"  [OK] {a['achado']}")
            continue
        A(f"  [{a['nivel']}] {a['codigo']}")
        A(f"      {a['achado']}")
        A(f"      porque: {a['porque']}")
        A(f"      acao:   {a['acao']}")
        A("")

    if r["bloqueia"]:
        A("  VEREDITO: nao fechar preco com este arquivo.")
        A("  O orcamento sairia com numero no lugar do que falta.")
    elif r["alerta"]:
        A("  VEREDITO: pode orcar, com as pendencias acima escritas no PDF.")
    else:
        A("  VEREDITO: pode orcar.")
    return "\n".join(L)


if __name__ == "__main__":
    alvo = sys.argv[1]
    r = conferir(alvo)
    if "--json" in sys.argv:
        print(json.dumps(r, ensure_ascii=False, indent=2))
    else:
        print(relatorio(r))
    sys.exit(2 if r["bloqueia"] else 0)
