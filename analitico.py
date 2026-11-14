"""
analitico.py — Orçamento por estado, com a parede aberta por TIPO do modelo.

Cada tipo de parede que existe no IFC vira uma linha de orçamento com o seu
próprio bloco e o seu próprio acabamento. Parede externa de 14 cm e divisória
interna de 9 cm têm preço e serviço diferentes — tratar as duas como iguais é
o erro que este módulo existe para evitar.

O que vem do modelo: tipo, espessura, área e vãos.
O que vem da ficha: faces de chapisco e massa, gesso, e bloco quando a
espessura não decide.

Uso:
    python analitico.py casa_tipos.ifc --uf BA --bdi 25
    python analitico.py casa_tipos.ifc --ficha ficha.json --uf RJ
"""
from __future__ import annotations

import argparse
import json
import sys
from decimal import Decimal

import sistemas
import concreto

from extrator import extrair
from ficha import Grupo, aplica_ficha, detectar
from precos import ESTADOS, preco

COMP = {
    "alvenaria": "103346",   # alvenaria de vedação bloco cerâmico (m²)
    "chapisco":  "87878",    # chapisco em alvenaria (m²)
    "massa":     "87529",    # massa única 1:2:8 (m²)
    "concreto":  "103675",   # concreto fck 25 (m³)
    "forma":     "92419",    # forma de peça (m²)
    "aco":       "92765",    # armação CA-50 (kg)
}

VERGA_B, VERGA_H = 0.14, 0.19
APOIO_M = 0.30


SISTEMA_ROTULO = {
    "ceramico": "alvenaria de bloco ceramico",
    "bloco_concreto": "alvenaria de bloco de concreto",
    "estrutural_concreto": "alvenaria estrutural de bloco de concreto",
    "celular": "alvenaria de bloco de concreto celular",
    "drywall": "parede drywall (gesso acartonado, estrutura metalica)",
}


class SemQuantitativo(ValueError):
    """Modelo lido e sem nada orçável. Não é falha do código: é veredito."""


def _verga_do_grupo(g: Grupo) -> float:
    """Comprimento de verga/contraverga: vão + 2 apoios de 30 cm."""
    total = 0.0
    for v in g.vaos:
        total += v["largura_m"] + 2 * APOIO_M                      # verga
        if v.get("tipo") == "janela":
            total += v["largura_m"] + 2 * APOIO_M                  # contraverga
    if g.vaos_presumidos:
        # vão presumido entra como janela: verga + contraverga
        total += g.vaos_presumidos * (0.90 + 2 * APOIO_M) * 2
    return total


def orcar(ifc: str, uf: str = "SP", bdi_pct: Decimal = Decimal("25"),
          ficha: dict | None = None, verbose: bool = False,
          edificacao: str = "unifamiliar",
          telha: str | None = None, aguas: int = 2,
          vao_tesoura_m: float | None = None,
          piscina_m2: float | None = None,
          piscina_profundidade_m: float = 1.4) -> dict:
    if uf not in ESTADOS:
        raise ValueError(f"UF inválida: {uf}")

    grupos = aplica_ficha(detectar(ifc), ficha or {})
    dados = extrair(ifc)

    # A NBR 16055 §17.3.1 permite reduzir a armadura mínima em 34% em
    # construção de até dois pavimentos. O número de pavimentos vem do modelo,
    # não do default: aplicar a redução numa torre de 12 andares subestima o aço.
    n_niveis = len(dados.get("andares") or []) or 1
    ate_dois_pavimentos = n_niveis <= 2

    volume_concreto = sum(i["quantidade"] for i in dados["itens"]
                          if i["tipo"] in ("IfcSlab", "IfcColumn", "IfcBeam"))
    aco_estrutura = volume_concreto * 90
    forma_estrutura = volume_concreto * 6

    itens, pendentes = [], []

    # Volume declarado que veio fora de m³ (Revit grava litros com comprimento em
    # mm) já foi convertido em extrator.py contra área × espessura do próprio
    # arquivo. A conversão tem de aparecer: número corrigido em silêncio é
    # número não auditável.
    convertidos = [i for i in dados["itens"] if i.get("conversao")]
    if convertidos:
        fator = convertidos[0]["conversao"]
        pendentes.append(
            f"VOLUME CONVERTIDO: {len(convertidos)} elemento(s) declaram volume "
            f"fora de m3 (fator {fator:g}) — conferido contra area x espessura "
            f"declaradas no arquivo, nao presumido")
    comprimento_verga = 0.0

    def linha_cod(etapa: str, codigo: str, desc: str, qtd: float, un: str) -> None:
        if qtd <= 0:
            return
        p = preco(codigo, uf)
        if not p:
            pendentes.append(f"{desc} (cód. {codigo})")
            return
        itens.append({"etapa": etapa, "descricao": desc, "codigo": codigo,
                      "unidade": p["unidade"] or un, "quantidade": round(qtd, 2),
                      "preco": p["preco"], "total": round(qtd * p["preco"], 2)})
        if verbose:
            print(f"  {p['codigo']} {p['preco']:>9.2f} x {qtd:>9.2f} = "
                  f"{qtd * p['preco']:>12.2f}  {desc[:50]}")

    def linha(etapa: str, chave: str, desc: str, qtd: float, un: str) -> None:
        linha_cod(etapa, COMP[chave], desc, qtd, un)

    for g in grupos:
        # Camada de acabamento modelada como parede (1-3 cm): cobrar alvenaria
        # de bloco nela é vender reboco como parede. Sai do orçamento e entra
        # como pendência declarada.
        if g.espessura_cm and g.espessura_cm < 5:
            pendentes.append(
                f"{g.nome} - {g.area_bruta:.1f} m2 de revestimento modelado como "
                f"parede: nao orcado como alvenaria")
            continue
        area = g.area_liquida
        if area <= 0:
            continue

        # O sistema construtivo decide a composição. Antes a escolha era sempre
        # bloco cerâmico pela espessura mais próxima — uma parede de drywall de
        # 12,5 cm saía como bloco 14x19x29, sem alerta.
        tem_vao = bool(g.vaos or g.vaos_presumidos)
        funcao = sistemas.classificar_funcao(g.predefined, g.nome_tipo, g.nome)
        dec = sistemas.decidir(g.materiais, g.espessura_cm, tem_vao, area,
                               g.nome_tipo, funcao)
        for aviso in dec.avisos:
            pendentes.append(f"{g.nome} - {aviso}")
        # Vão que engole a parede indica abertura medida ou vinculada errado, e
        # vale tanto para grupo orçado quanto recusado: num caso a parede é
        # suborçada, no outro o motivo da recusa fica escondido atrás disso.
        if g.paredes_vao_excedido:
            pendentes.append(
                f"{g.nome} - {g.paredes_vao_excedido} vao(s) maior(es) que a "
                f"parede: {g.area_vao_excedido:.1f} m2 RECORTADOS — o vao "
                f"atravessa varios elementos; deduzida apenas a parte que cai "
                f"dentro desta parede")

        cod = dec.codigo
        if cod is None:
            pendentes.append(f"{g.nome} - {area:.1f} m2 NAO ORCADOS: {dec.motivo}")
            continue

        rotulo = SISTEMA_ROTULO.get(dec.sistema, dec.sistema)

        if dec.composta:
            # Parede de concreto moldada in loco: o SINAPI não tem composição
            # por m², tem três partes. Receita composta em concreto.py.
            try:
                r = concreto.receita(
                    area, g.espessura_cm, tipo=edificacao,
                    armadura_dupla=bool((ficha or {}).get("armadura_dupla")),
                    ate_dois_pavimentos=ate_dois_pavimentos,
                    taxa_kg_m3=(ficha or {}).get("aco_kg_m3"))
            except ValueError as e:
                pendentes.append(f"{g.nome} - {area:.1f} m2 NAO ORCADOS: {e}")
                continue
            for etapa, codigo, desc, qtd, un in r["linhas"]:
                linha_cod(etapa, codigo, f"{g.nome} - {desc}", qtd, un)
            pendentes.append(f"{g.nome} - {r['ressalva']}")
            pendentes.append(
                f"{g.nome} - acabamento/estucamento da parede de concreto nao "
                f"incluido (grupo SINAPI proprio)")
            continue

        linha_cod("Alvenaria", cod,
                  f"{g.nome} - {rotulo}" + (" (aprox.)" if dec.aproximado else ""),
                  area, "m2")

        if dec.sistema == "drywall":
            # A composição de drywall já inclui chapa, montante, guia e
            # tratamento de juntas. Somar chapisco e massa contaria
            # revestimento que não existe no sistema.
            pass
        else:
            linha("Revestimento", "chapisco",
                  f"{g.nome} - chapisco ({g.acabamento['chapisco']} face(s))",
                  area * g.acabamento["chapisco"], "m2")
            linha("Revestimento", "massa",
                  f"{g.nome} - massa unica ({g.acabamento['massa']} face(s))",
                  area * g.acabamento["massa"], "m2")
            comprimento_verga += _verga_do_grupo(g)

        if g.acabamento.get("gesso") and dec.sistema != "drywall":
            pendentes.append(f"{g.nome} - gesso liso em parede (sem composicao na fonte)")

    if volume_concreto <= 0:
        # Laje, viga e pilar pesam mais que a alvenaria numa casa. Se o modelo
        # tem esses elementos e o IFC não declarou volume, o orçamento fecharia
        # sem estrutura e sem avisar — foi o que aconteceu na primeira rodada
        # neste modelo: R$ 123 mil para 3 pavimentos, zero laje.
        sem_qto = [i for i in dados["itens"]
                   if i["tipo"] in ("IfcSlab", "IfcColumn", "IfcBeam")
                   and not i["declarado"]]
        if sem_qto:
            pendentes.append(
                f"ESTRUTURA NAO ORCADA: {len(sem_qto)} elemento(s) de concreto "
                f"(lajes/vigas/pilares) sem quantidade no IFC — medir antes de "
                f"fechar o preco")

    linha("Estrutura", "concreto", "Concreto fck 25 MPa - lajes, vigas e pilares",
          volume_concreto, "m3")
    linha("Estrutura", "forma", "Forma de madeira - estrutura", forma_estrutura, "m2")
    linha("Estrutura", "aco", "Aco CA-50 - estrutura", aco_estrutura, "kg")

    if comprimento_verga > 0:
        linha("Vergas", "concreto", "Concreto das vergas e contravergas",
              comprimento_verga * VERGA_B * VERGA_H, "m3")
        linha("Vergas", "forma", "Forma das vergas",
              comprimento_verga * (2 * VERGA_H + VERGA_B), "m2")
        linha("Vergas", "aco", "Aco das vergas (1 fio 10 + estribos)",
              comprimento_verga * 0.917, "kg")

    # --- cobertura, esquadrias e piscina ---------------------------------
    from cobertura import medir_cobertura
    from cobertura import receita as receita_cobertura
    from esquadrias import janela as esq_janela
    from esquadrias import medir_aberturas
    from esquadrias import porta as esq_porta
    from piscina import receita as receita_piscina

    cob = medir_cobertura(ifc)
    if cob["area_m2"] > 0:
        try:
            rc = receita_cobertura(cob["area_m2"], telha=telha, aguas=aguas,
                                   vao_tesoura_m=vao_tesoura_m)
            for etapa, codigo, desc, qtd, un in rc["linhas"]:
                linha_cod(etapa, codigo, desc, qtd, un)
            pendentes.extend(rc["avisos"])
        except ValueError as e:
            pendentes.append(f"COBERTURA NAO ORCADA: {e}")
    elif cob["elementos"]:
        pendentes.append(
            f"{cob['elementos']} elemento(s) de telhado no modelo sem area "
            f"medivel: cobertura NAO orcada")

    ab = medir_aberturas(ifc)
    if ab["portas"]:
        largura = None
        if ab["larguras_cm"]:
            ordenadas = sorted(ab["larguras_cm"])
            largura = ordenadas[len(ordenadas) // 2]      # mediana, em cm
        try:
            rp = esq_porta(ab["portas"], largura_cm=largura)
            for etapa, codigo, desc, qtd, un in rp["linhas"]:
                linha_cod(etapa, codigo, desc, qtd, un)
            pendentes.extend(rp["avisos"])
        except ValueError as e:
            pendentes.append(f"PORTAS NAO ORCADAS: {e}")
    if ab["janelas_m2"] > 0:
        try:
            rj = esq_janela(ab["janelas_m2"])
            for etapa, codigo, desc, qtd, un in rj["linhas"]:
                linha_cod(etapa, codigo, desc, qtd, un)
            pendentes.extend(rj["avisos"])
        except ValueError as e:
            pendentes.append(f"JANELAS NAO ORCADAS: {e}")
    elif ab.get("janelas_sem_medida"):
        pendentes.append(
            f"{ab['janelas_sem_medida']} janela(s) sem medida de geometria: "
            f"nao orcadas")

    if piscina_m2:
        try:
            rpi = receita_piscina(piscina_m2,
                                  profundidade_m=piscina_profundidade_m)
            for etapa, codigo, desc, qtd, un in rpi["linhas"]:
                linha_cod(etapa, codigo, desc, qtd, un)
            pendentes.extend(rpi["avisos"])
        except ValueError as e:
            pendentes.append(f"PISCINA NAO ORCADA: {e}")

    if not itens:
        # orçamento de zero reais não é orçamento: é falha de leitura disfarçada
        raise SemQuantitativo(
            "o modelo não tem quantitativo aproveitável — verifique unidade, "
            "área de parede e tipos de elemento")

    direto = sum(Decimal(str(i["total"])) for i in itens)
    bdi = direto * bdi_pct / 100
    return {
        "obra": dados["obra"], "arquivo": dados["arquivo"], "uf": uf,
        "referencia": f"SINAPI {uf} 06/2026 (ISD)",
        "grupos": [{"nome": g.nome, "paredes": g.paredes,
                    "area_bruta": g.area_bruta,
                    "area_liquida": round(g.area_liquida, 2),
                    "espessura_cm": g.espessura_cm, "origem": g.origem_espessura,
                    "bloco": g.bloco, **g.acabamento,
                    "vaos": g.vaos_detectados, "presumidos": g.vaos_presumidos}
                   for g in grupos],
        "area_parede": round(sum(g.area_bruta for g in grupos), 2),
        "area_liquida": round(sum(g.area_liquida for g in grupos), 2),
        "volume_concreto": round(volume_concreto, 2),
        "verga_m": round(comprimento_verga, 2),
        "itens": itens, "pendentes": pendentes, "faltando": pendentes,
        "total_direto": float(direto), "bdi_pct": float(bdi_pct),
        "bdi": float(bdi), "total": float(direto + bdi),
    }


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("ifc")
    ap.add_argument("--uf", default="SP")
    ap.add_argument("--bdi", type=float, default=25)
    ap.add_argument("--ficha")
    ap.add_argument("--forcar", action="store_true",
                    help="orcar mesmo com bloqueio da conferencia")
    ap.add_argument("--edificacao", default="unifamiliar",
                    choices=["unifamiliar", "multifamiliar"],
                    help="define a composicao de parede de concreto")
    ap.add_argument("--telha", default=None,
                    help="ceramica_portuguesa | ceramica_colonial | concreto | "
                         "fibrocimento | fibrocimento_curto | aco | "
                         "termoacustica | estrutural_fibrocimento")
    ap.add_argument("--aguas", type=int, default=2,
                    help="numero de aguas do telhado (2 ou mais)")
    ap.add_argument("--vao-tesoura", type=float, default=None,
                    dest="vao_tesoura", help="vao da tesoura de madeira, em m")
    ap.add_argument("--piscina", type=float, default=None,
                    help="area do espelho d'agua da piscina, em m2")
    ap.add_argument("--piscina-profundidade", type=float, default=1.4,
                    dest="piscina_prof", help="profundidade media, em m")
    a = ap.parse_args()
    fj = json.loads(open(a.ficha, encoding="utf-8").read()) if a.ficha else None

    # O gate roda de verdade. Antes, conferencia.py saia com exit 2 e este
    # script orcava o mesmo arquivo: o Quickstart do README manda rodar os dois
    # em sequencia, entao o bloqueio nao bloqueava nada.
    from conferencia import conferir
    try:
        conf = conferir(a.ifc)
    except Exception as e:                                   # noqa: BLE001
        print(f"nao foi possivel conferir o arquivo: {type(e).__name__}: {e}")
        sys.exit(3)
    if conf.get("bloqueia") and not a.forcar:
        bloq = [x for x in conf.get("achados", []) if x["nivel"] == "BLOQUEIA"]
        print(f"NAO ORCADO: a conferencia bloqueou este arquivo "
              f"({len(bloq)} bloqueio(s)).")
        for x in bloq:
            print(f"  [{x['codigo']}] {x['achado']}")
            print(f"      {x['porque']}")
        print("\nPara orcar mesmo assim: --forcar")
        sys.exit(2)

    try:
        o = orcar(a.ifc, a.uf, Decimal(str(a.bdi)), fj, verbose=True,
                  edificacao=a.edificacao, telha=a.telha, aguas=a.aguas,
                  vao_tesoura_m=a.vao_tesoura, piscina_m2=a.piscina,
                  piscina_profundidade_m=a.piscina_prof)
    except SemQuantitativo as e:
        print(f"\nNAO ORCADO: {e}")
        sys.exit(2)
    print(f"\n{o['obra']} - {o['referencia']}")
    for g in o["grupos"]:
        print(f"  {g['nome']:<26} {g['paredes']} paredes {g['area_bruta']:>7.2f} m2  "
              f"esp {g['espessura_cm']} ({g['origem']}) bloco {g['bloco']}")
    print(f"custo direto R$ {o['total_direto']:,.2f} - BDI {o['bdi_pct']:.0f}% - "
          f"TOTAL R$ {o['total']:,.2f}")
    if o["pendentes"]:
        print("pendencias:", "; ".join(o["pendentes"]))
