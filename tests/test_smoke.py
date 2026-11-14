"""Smoke tests: the pipeline against the sample models that ship with the repo.

Each case asserts a number that was measured on this machine, not a range and not
"it runs". If a refactor changes the block count or the price index, the test fails.

    python -m unittest discover -s tests -v
"""

from __future__ import annotations

import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def run(script: str, *args: str, timeout: int = 300) -> subprocess.CompletedProcess:
    """Run a module the way a user would, and keep stdout/stderr for the assertion."""
    return subprocess.run(
        [sys.executable, str(ROOT / script), *args],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
        cwd=ROOT, timeout=timeout,
    )


def brl(text: str) -> float:
    """'R$ 42,179.53' -> 42179.53 (Python prints thousands with a comma)."""
    return float(text.replace(",", ""))


class TestRefusal(unittest.TestCase):
    """The gate must refuse a model that would produce a plausible wrong number."""

    def test_refuses_model_whose_openings_are_not_linked(self):
        # casa_completa.ifc has a door and a window with no IfcOpeningElement:
        # the wall would be priced solid, and lintels would silently disappear.
        out = run("conferencia.py", "casa_completa.ifc")
        self.assertEqual(out.returncode, 2, out.stdout + out.stderr)
        self.assertIn("SEM_VOES", out.stdout)
        self.assertIn("nao fechar preco", out.stdout)

    def test_accepts_model_whose_openings_are_linked(self):
        out = run("conferencia.py", "casa_vaos.ifc")
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.assertIn("pode orcar", out.stdout)


class TestQuantities(unittest.TestCase):
    def test_block_count_from_wall_axis_not_bounding_box(self):
        # 5 walls (4 x 14 cm + 1 x 9 cm) -> 1,864 blocks of 14x19x29 / 9x19x29.
        # Reading the block designation length-first gives 3,951 here, which is
        # why this number is pinned to a test.
        out = run("execucao.py", "casa_tipos.ifc")
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.assertIn("paredes 5", out.stdout)
        self.assertIn("blocos 1864", out.stdout)

    def test_void_without_position_does_not_crash_the_report(self):
        # casa_tipos.ifc carries a void whose offset along the wall is unknown
        # (the export did not place it). The plan stays valid; the report prints
        # "offset ?" instead of raising TypeError on a None format.
        out = run("execucao.py", "casa_tipos.ifc")
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.assertIn("offset ?", out.stdout)


class TestPricing(unittest.TestCase):
    def test_budget_per_state_changes_the_total(self):
        sp = run("analitico.py", "casa_tipos.ifc", "--uf", "SP")
        rj = run("analitico.py", "casa_tipos.ifc", "--uf", "RJ")
        self.assertEqual(sp.returncode, 0, sp.stdout + sp.stderr)
        self.assertEqual(rj.returncode, 0, rj.stdout + rj.stderr)

        sp_cost = brl(re.search(r"custo direto R\$ ([\d.,]+)", sp.stdout).group(1))
        rj_cost = brl(re.search(r"custo direto R\$ ([\d.,]+)", rj.stdout).group(1))

        # Números atualizados quando o sistema construtivo passou a decidir a
        # composição: a divisória de 9 cm era orçada com a composição de bloco
        # de 14 cm (103346) e agora usa a de 9 cm (103322).
        # Diferença: 16,80 m² × (97,05 − 67,43) = R$ 497,62 em SP.
        # Depois subiram com esquadrias (portas e janelas passaram a ser
        # precificadas): SP 41.681,91 + 1.074,37 (1 kit de porta 91333,
        # frisada popular 80x210) = 42.756,28.
        self.assertAlmostEqual(sp_cost, 42756.28, places=2)
        self.assertAlmostEqual(rj_cost, 47847.54, places=2)
        # SINAPI RJ is ~12% above SP for the same model: a single national price
        # would be wrong in both states.
        self.assertAlmostEqual(rj_cost / sp_cost, 1.1191, places=3)

    def test_wall_thickness_selects_its_own_composition(self):
        # O motor antigo usava 103346 (bloco 14 cm) para toda parede, porque a
        # espessura não escolhia a composição. Agora 9 cm e 14 cm têm preço
        # próprio — é a diferença entre um orçamento e uma média.
        out = run("analitico.py", "casa_tipos.ifc", "--uf", "SP")
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.assertIn("103322", out.stdout)     # bloco cerâmico 9x19x39
        self.assertIn("103346", out.stdout)     # bloco cerâmico 14x19x29


class TestUnits(unittest.TestCase):
    def test_wall_thickness_comes_from_the_model(self):
        # The 14 cm walls and the 9 cm partition must not be averaged into one line.
        out = run("analitico.py", "casa_tipos.ifc", "--uf", "SP")
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.assertIn("Alvenaria 14 externa", out.stdout)
        self.assertIn("Alvenaria 9 interna", out.stdout)
        self.assertIn("100.80 m2", out.stdout)
        self.assertIn("16.80 m2", out.stdout)


class TestIFC2X3(unittest.TestCase):
    """IFC2X3 sem IfcQuantity: a area sai da geometria, e geometria falha calada.

    Duas armadilhas reais, medidas neste arquivo:

      1. a representacao "Axis" e uma curva de 2 pontos, e create_shape nela
         devolve geometria sem area — o que se mede e o "Body";
      2. o Shape de create_shape precisa continuar vivo: em temporario o buffer
         e coletado antes da leitura e as 107 paredes somavam 0,0 m2 sem erro,
         derrubando o orcamento inteiro em silencio.
    """

    VIVIENDA = ROOT / "validacao" / "vivienda" / "VIVIENDA.ifc"
    EXEMPLO = ROOT / "validacao" / "example.ifc"

    @unittest.skipUnless(VIVIENDA.exists(), "VIVIENDA.ifc ausente no clone")
    def test_ifc2x3_walls_are_measured(self):
        # --forcar de proposito: a VIVIENDA é BLOQUEADA pelo gate
        # (ESTRUTURA_SEM_VOLUME), e desde que o gate passou a valer na CLI o
        # orçamento só sai sob declaração explícita. Este teste fixa a MEDIÇÃO
        # das paredes, não o veredito.
        out = run("analitico.py", str(self.VIVIENDA), "--forcar", timeout=600)
        self.assertEqual(out.returncode, 0, out.stderr[-1200:])
        # O custo passou por três estados: R$ 98.916,73 (paredes de concreto
        # orçadas como bloco cerâmico — número grande e sistema errado),
        # R$ 5.204,60 (recusadas por inteiro) e agora R$ 77.779,79 com a
        # composição composta: concretagem 99432 + fôrma 102576 + aço pela
        # NBR 16055 §17.3.1 a 18,84 kg/m³ (12 pavimentos, sem redução).
        direto = brl(re.search(r"custo direto R\$ ([\d.,]+)", out.stdout).group(1))
        # 77.779,79 -> 79.869,35: 14,0 m² de vãos maiores que a parede deixaram
        # de ser deduzidos por inteiro — deduz-se só a interseção com a parede
        # (2,6 m² dos 14,0). 11,4 m² a mais de parede × 0,20 m = 2,28 m³:
        # concreto 1.582,71 + fôrma 140,90 + aço 366,86 = 2.090,47 ≈ o delta.
        # 79.869,35 -> 105.153,21 quando portas e janelas passaram a ser
        # precificadas: 12 kits de porta 91333 (12 x 1.074,37 = 12.892,44) e
        # 33,80 m² de janela 94570 (33,80 x 366,61 = 12.391,42). Soma exata.
        self.assertAlmostEqual(direto, 105153.21, places=2)
        self.assertIn("Concretagem de parede", out.stdout)

    @unittest.skipUnless(VIVIENDA.exists(), "VIVIENDA.ifc ausente no clone")
    def test_ifc2x3_conference_does_not_crash(self):
        # IFC2X3 nao tem IfcPipeSegment: by_type levanta RuntimeError e o modelo
        # deixava de ser conferido. Tem de sair relatorio, nao excecao.
        out = run("conferencia.py", str(self.VIVIENDA))
        self.assertIn(out.returncode, (0, 2), out.stderr[-800:])
        self.assertIn("107 paredes", out.stdout)
        self.assertNotIn("Traceback", out.stderr)

    @unittest.skipUnless(EXEMPLO.exists(), "example.ifc ausente no clone")
    def test_ifc2x3_hydraulics_does_not_crash(self):
        # O mesmo by_type("IfcPipeSegment") derrubava o modulo hidraulico, que
        # so foi corrigido depois da conferencia. Modelo 2X3 tem de devolver
        # 0 trechos com a pendencia escrita, nunca excecao.
        out = run("hidraulica.py", str(self.EXEMPLO), timeout=300)
        self.assertEqual(out.returncode, 0, out.stderr[-800:])
        self.assertIn("trechos", out.stdout)
        self.assertNotIn("Traceback", out.stderr)


class TestSistemaConstrutivo(unittest.TestCase):
    """A parede tem sistema, e o sistema decide a composição.

    Antes desta camada existia uma única composição (103346, bloco cerâmico) e a
    escolha era por espessura mais próxima: drywall de 12,5 cm virava bloco
    14x19x29, parede de concreto virava bloco, e o orçamento saía com o sistema
    trocado sem emitir pendência.
    """

    def test_drywall_is_priced_as_drywall_not_ceramic_block(self):
        import sistemas
        d = sistemas.decidir(
            [("GypsumBoard_Drywall_12.5mm", 1.25), ("Metal - Stud Layer", 9.0),
             ("Insulation_MineralWool_InDryWall_Lambda0.040", 6.0)],
            12.5, tem_vao=False, area_m2=30.0)
        self.assertEqual(d.sistema, "drywall")
        self.assertEqual(d.codigo, "96358")

    def test_drywall_with_opening_changes_composition(self):
        import sistemas
        d = sistemas.decidir([("GypsumBoard_Drywall_12.5mm", 1.25)], 12.5,
                             tem_vao=True, area_m2=30.0)
        self.assertEqual(d.codigo, "96359")

    def test_steel_frame_is_refused_not_guessed(self):
        # Light steel framing não tem composição SINAPI: preço por cotação.
        import sistemas
        d = sistemas.decidir([("Light Steel Framing", 9.0)], 9.0, area_m2=30.0)
        self.assertEqual(d.sistema, "steel_frame")
        self.assertIsNone(d.codigo)

    def test_concrete_wall_uses_the_composed_recipe(self):
        # Antes: recusada. Antes disso: orçada como bloco cerâmico. Agora usa a
        # composição composta (concretagem + fôrma + armação da NBR 16055).
        import sistemas
        d = sistemas.decidir([("Concrete - Cast In Situ", 20.0)], 20.0, area_m2=385.0)
        self.assertEqual(d.sistema, "concreto_moldado")
        self.assertTrue(d.composta)
        self.assertIsNotNone(d.codigo)

    def test_silicate_block_is_flagged_as_approximation(self):
        # Kalksandstein não é bloco vazado de concreto do SINAPI: orça pela
        # composição equivalente, mas declara a aproximação.
        import sistemas
        d = sistemas.decidir([("Kalksandstein 2816491304", 19.0)], 19.0, area_m2=50.0)
        self.assertEqual(d.sistema, "bloco_concreto")
        self.assertTrue(d.aproximado)
        self.assertIsNotNone(d.codigo)

    def test_thickness_outside_the_table_is_refused(self):
        # 24 cm não existe na tabela: a mais próxima é 19 cm, 5 cm de erro.
        # Escolher a "mais próxima" aqui seria vender outro bloco pelo preço
        # de um que não é o do modelo.
        import sistemas
        d = sistemas.decidir([("Kalksandstein 2816491304", 24.0)], 24.0, area_m2=50.0)
        self.assertIsNone(d.codigo)
        self.assertIn("fora da faixa", d.motivo)

    def test_thickest_layer_decides_the_system(self):
        # Alvenaria com placa de gesso colada é alvenaria, não drywall: quem
        # decide é a camada mais espessa, não a ordem da lista.
        import sistemas
        d = sistemas.decidir([("Gypsum Board", 1.25), ("Masonry - Brick", 14.0)],
                             14.0, area_m2=30.0)
        self.assertEqual(d.sistema, "ceramico")


class TestFuncaoDaParede(unittest.TestCase):
    """Função não é sistema construtivo: é para que a parede serve.

    O motor lia toda IfcWall como vedação. Muro de arrimo (IfcWall com
    PredefinedType RETAININGWALL) recebia composição de alvenaria de bloco —
    erro de ordem de grandeza, e comum em casa com terreno inclinado.
    """

    def test_predefined_type_retainingwall_is_arrimo(self):
        import sistemas
        self.assertEqual(sistemas.classificar_funcao("RETAININGWALL"), "arrimo")

    def test_name_fallback_when_predefined_is_none(self):
        # Metade dos exports reais não preenche PredefinedType.
        import sistemas
        self.assertEqual(
            sistemas.classificar_funcao("", "Muro de Arrimo - fundo do lote"), "arrimo")

    def test_partitioning_wall_is_still_priceable(self):
        import sistemas
        d = sistemas.decidir([("Masonry - Brick", 14.0)], 14.0, area_m2=30.0,
                             funcao=sistemas.classificar_funcao("PARTITIONING"))
        self.assertEqual(d.codigo, "103346")

    def test_retaining_wall_is_refused_not_priced_as_masonry(self):
        import sistemas
        d = sistemas.decidir([("Masonry - Brick", 20.0)], 20.0, area_m2=40.0,
                             funcao="arrimo")
        self.assertIsNone(d.codigo)
        self.assertEqual(d.sistema, "arrimo")
        self.assertIn("arrimo", d.motivo)

    def test_shear_wall_is_refused(self):
        import sistemas
        d = sistemas.decidir([("Concrete - Cast In Situ", 15.0)], 15.0,
                             area_m2=40.0, funcao="cisalhamento")
        self.assertIsNone(d.codigo)


class TestGateExecutado(unittest.TestCase):
    """O gate tem de bloquear de verdade, não só imprimir 'exit 2'.

    Antes, conferencia.py saía com exit 2 e analitico.py orçava o mesmo arquivo
    — e o Quickstart do README ensina a rodar os dois em sequência. O bloqueio
    não bloqueava nada, e o número saía.
    """

    def test_blocked_model_is_not_priced_by_the_cli(self):
        out = run("analitico.py", "casa_completa.ifc")      # portas sem vão
        self.assertEqual(out.returncode, 2, out.stdout + out.stderr)
        self.assertIn("NAO ORCADO", out.stdout)
        self.assertNotIn("custo direto", out.stdout)

    def test_forcar_prices_a_blocked_model(self):
        # O risco existe, mas tem de ser escolhido, não herdado do default.
        out = run("analitico.py", "casa_completa.ifc", "--forcar")
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.assertIn("custo direto", out.stdout)

    def test_refusal_is_a_message_not_a_traceback(self):
        out = run("analitico.py", "validacao/example.ifc")
        self.assertEqual(out.returncode, 2, out.stdout[-600:] + out.stderr[-600:])
        self.assertNotIn("Traceback", out.stderr)
        self.assertIn("NAO ORCADO", out.stdout)

    def test_sem_quantitativo_keeps_the_valueerror_contract(self):
        import analitico
        self.assertTrue(issubclass(analitico.SemQuantitativo, ValueError))


class TestParedeDeConcreto(unittest.TestCase):
    """Parede de concreto: o SINAPI não tem composição por m², tem três partes.

    Antes esta parede era orçada como bloco cerâmico (VIVIENDA: R$ 98.916,73 de
    número plausível e sistema errado) ou recusada por inteiro (R$ 5.204,60).
    """

    def test_taxa_aco_minima_da_norma(self):
        # NBR 16055 §17.3.1: 0,09% vertical + 0,15% horizontal, aço 7.850 kg/m³
        import concreto
        self.assertAlmostEqual(concreto.taxa_aco_kg_m3(ate_dois_pavimentos=False),
                               18.84, places=2)

    def test_reducao_de_dois_pavimentos(self):
        import concreto
        self.assertAlmostEqual(concreto.taxa_aco_kg_m3(ate_dois_pavimentos=True),
                               12.43, places=2)

    def test_armadura_dupla_aplica_vertical_nas_duas_faces(self):
        import concreto
        self.assertAlmostEqual(
            concreto.taxa_aco_kg_m3(armadura_dupla=True, ate_dois_pavimentos=False),
            25.90, places=2)

    def test_receita_tem_concretagem_forma_e_aco(self):
        import concreto
        r = concreto.receita(100.0, 15.0, ate_dois_pavimentos=False)
        codigos = [l[1] for l in r["linhas"]]
        self.assertIn("99432", codigos)     # concretagem unifamiliar
        self.assertIn("102576", codigos)    # fôrma unifamiliar
        self.assertIn("92765", codigos)     # aço
        self.assertAlmostEqual(r["volume_m3"], 15.0, places=2)
        self.assertAlmostEqual(r["forma_m2"], 200.0, places=2)   # duas faces

    def test_multifamiliar_usa_as_outras_composicoes(self):
        import concreto
        codigos = [l[1] for l in concreto.receita(100.0, 15.0, tipo="multifamiliar")["linhas"]]
        self.assertIn("99435", codigos)
        self.assertIn("102573", codigos)

    def test_parede_sem_espessura_recusa(self):
        import concreto
        with self.assertRaises(ValueError):
            concreto.receita(100.0, None)

    def test_concreto_nao_e_detectado_como_bloco(self):
        import sistemas
        d = sistemas.decidir([("Concrete - Cast In Situ", 20.0)], 20.0, area_m2=385)
        self.assertEqual(d.sistema, "concreto_moldado")
        self.assertTrue(d.composta)


class TestVolumeDeclarado(unittest.TestCase):
    """O volume declarado não traz unidade — e o Revit grava litros.

    Ifc4_SampleHouse.ifc: laje de 146,199 m² com 470 mm declara GrossVolume
    68713,5564. Lido como m³, o concreto de uma casa de 5 paredes sai em
    81.956 m³ e o orçamento em R$ 165.271.883,71 — com veredito verde. A
    conferência usa área × espessura que o próprio arquivo declara.
    """

    def test_litros_viram_metros_cubicos(self):
        from extrator import _coerir_volume
        q = {"GrossArea": 146.19905625}
        v, fator = _coerir_volume(68713.5564375001, q, "IfcSlab")
        self.assertAlmostEqual(v, 68.7136, places=3)
        self.assertEqual(fator, 1e-3)

    def test_volume_correto_nao_e_tocado(self):
        from extrator import _coerir_volume
        q = {"GrossArea": 100.0}                          # 100 m2 x 0,20 m = 20
        v, fator = _coerir_volume(20.0, q, "IfcSlab")
        self.assertEqual(fator, 1.0)
        self.assertEqual(v, 20.0)

    def test_erro_que_nao_e_de_unidade_nao_e_convertido(self):
        # 0,60 m de espessura é feio, mas é espessura: não inventar conversão
        from extrator import _coerir_volume
        v, fator = _coerir_volume(60.0, {"GrossArea": 100.0}, "IfcSlab")
        self.assertEqual(fator, 1.0)
        self.assertEqual(v, 60.0)

    def test_volume_sem_area_declarada_nao_e_conferido(self):
        from extrator import _coerir_volume
        v, fator = _coerir_volume(68713.5564, {}, "IfcSlab")
        self.assertEqual(fator, 1.0)

    def test_width_de_laje_nao_e_espessura(self):
        # Width de Qto_SlabBaseQuantities é a largura em planta (8 m numa laje
        # de 9,6 m3 e 80 m2, espessura real 12 cm): não pode virar espessura.
        from extrator import _coerir_volume
        v, fator = _coerir_volume(9.6, {"GrossArea": 80.0, "Width": 8.0}, "IfcSlab")
        self.assertEqual(fator, 1.0)
        self.assertAlmostEqual(v, 9.6, places=4)

    def test_pilar_mede_secao_pelo_comprimento_nao_espessura(self):
        # Tubo de aço de 6 m, seção 0,07 m², volume 0,42 m³: correto. Lido como
        # espessura daria 6 m, e o modelo inteiro era bloqueado por isso.
        from extrator import _coerir_volume
        q = {"Length": 6000.0, "OuterSurfaceArea": 0.07}
        v, fator = _coerir_volume(0.42, q, "IfcColumn", 0.001)
        self.assertEqual(fator, 1.0)
        self.assertAlmostEqual(v, 0.42, places=2)


class TestVaosNaUnidadeDoArquivo(unittest.TestCase):
    """A medida do vão tem de levar a escala do arquivo.

    ficha._vaos_por_parede chamava _medidas_da_abertura sem o argumento escala,
    então num modelo em milímetros o vão virava mm², superava a área da parede
    e a parede saía do orçamento sem aviso (Ifc4_SampleHouse.ifc: 79,74 m² de
    parede contra 12.579.500 de "vão", área líquida zero).
    """

    def test_escala_chega_na_medida_do_vao(self):
        import geometria
        import ficha
        vistas = []
        original = geometria.medidas_do_elemento

        def espiao(abertura, escala=1.0):
            vistas.append(escala)
            return original(abertura, escala)

        geometria.medidas_do_elemento = espiao
        try:
            ficha.detectar(str(Path(__file__).resolve().parents[1] / "casa_vaos.ifc"))
        finally:
            geometria.medidas_do_elemento = original
        self.assertTrue(vistas, "nenhum vão medido: o teste não exercitou nada")
        self.assertTrue(all(isinstance(e, float) and e > 0 for e in vistas),
                        f"escala não repassada: {vistas[:5]}")

    def test_o_ciclo_ficha_execucao_nao_existe_mais(self):
        """ficha e execucao não podem se importar: foi essa junta que escondeu
        o bug da escala, com um lazy import mascarando a dependência."""
        import subprocess
        import sys
        raiz = str(Path(__file__).resolve().parents[1])
        for modulo, proibido in (("ficha", "execucao"), ("execucao", "ficha")):
            r = subprocess.run(
                [sys.executable, "-c",
                 f"import sys, {modulo}; print('{proibido}' in sys.modules)"],
                cwd=raiz, capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr[-600:])
            self.assertEqual(r.stdout.strip(), "False",
                             f"importar {modulo} ainda arrasta {proibido}")

    def test_area_liquida_nunca_excede_a_bruta(self):
        # invariante de sanidade que o bug violava em ordem de grandeza
        import ficha
        for g in ficha.detectar(str(Path(__file__).resolve().parents[1] / "casa_vaos.ifc")):
            self.assertLessEqual(g.area_vaos, g.area_bruta * 1.05,
                                 f"{g.nome}: vão maior que a parede")


class TestUnidadesDeclaradas(unittest.TestCase):
    """O IFC declara comprimento, área e volume SEPARADAMENTE.

    Ler só o comprimento e elevar ao quadrado acerta por acidente em arquivo de
    metro e erra por 10⁶ em arquivo que declara comprimento em mm e área em m² —
    que é o que o Revit faz. Áreas e volumes agora saem da unidade declarada.
    """

    class _U:
        def __init__(self, nome, prefixo=None):
            self.Name, self.Prefix = nome, prefixo

        def is_a(self, n):
            return n == "IfcSIUnit"

    def _f(self, nome, prefixo=None) -> float:
        import unidades
        v = unidades._fator_si(self._U(nome, prefixo))
        assert v is not None, f"prefixo/base não reconhecidos: {prefixo}{nome}"
        return v

    def test_metro(self):
        self.assertEqual(self._f("METRE"), 1.0)

    def test_milimetro(self):
        self.assertAlmostEqual(self._f("METRE", "MILLI"), 1e-3)

    def test_metro_quadrado_prefixado(self):
        self.assertAlmostEqual(self._f("SQUARE_METRE", "MILLI"), 1e-6)
        self.assertAlmostEqual(self._f("SQUARE_METRE", "CENTI"), 1e-4)

    def test_metro_cubico_prefixado(self):
        self.assertAlmostEqual(self._f("CUBIC_METRE", "MILLI"), 1e-9)

    def test_area_declarada_vem_do_arquivo(self):
        import ifcopenshell
        import unidades
        m = ifcopenshell.open(str(Path(__file__).resolve().parents[1] / "casa_vaos.ifc"))
        u = unidades.unidades_do_ifc(m)
        self.assertEqual(u["comprimento"], 1.0)
        # área pode não estar declarada, mas nunca pode sair do comprimento²
        self.assertIn(u["area"], (1.0, None, 1e-6))

    def test_normalizar_qtos_converte_area_e_volume(self):
        from extrator import _normalizar_qtos
        q = {"GrossArea": 2.0, "NetVolume": 3.0, "Length": 4.0}
        _normalizar_qtos(q, 1e-6, 1e-9)
        self.assertAlmostEqual(q["GrossArea"], 2e-6)
        self.assertAlmostEqual(q["NetVolume"], 3e-9)
        self.assertEqual(q["Length"], 4.0)      # comprimento não é tocado aqui


class TestSobreposicaoDoVao(unittest.TestCase):
    """Vão que atravessa várias paredes não pode ser deduzido inteiro em cada uma.

    Ifc4_Revit_ARC: parede de 4,541 × 2,70 m recebe IfcOpeningElement de
    12,446 × 3,90 m que só encosta na esquina dela. Deduzir o vão inteiro levava
    a área a -42,56 m² — a parede desaparecia do orçamento.
    """

    PAREDE = {"inicio": [0.0, 0.0], "fim": [4.0, 0.0], "base": 0.0,
              "altura": 2.7, "comprimento": 4.0, "espessura": 0.15}

    @staticmethod
    def _caixa(x0, x1, y0, y1, z0, z1):
        import numpy as np
        return np.array([[x, y, z] for x in (x0, x1) for y in (y0, y1)
                         for z in (z0, z1)], dtype=float)

    def _area(self, v) -> float:
        from geometria import sobreposicao_vao
        r = sobreposicao_vao(v, self.PAREDE)
        assert r is not None, "sobreposição deveria ser calculável"
        return r

    def test_vao_que_cabe_e_deduzido_inteiro(self):
        self.assertAlmostEqual(self._area(self._caixa(1.0, 2.0, -0.05, 0.05, 0.0, 2.1)),
                               2.1, places=2)

    def test_vao_maior_que_a_parede_e_recortado(self):
        self.assertAlmostEqual(
            self._area(self._caixa(0.0, 12.446, -0.5, 0.5, 0.0, 3.9)),
            4.0 * 2.7, places=2)

    def test_vao_fora_da_parede_da_zero_nao_full(self):
        # zero é RESPOSTA (o vazio não é desta parede), não falha de cálculo
        self.assertEqual(self._area(self._caixa(-12.0, -3.0, -20.0, -17.0, -1.2, 2.7)),
                         0.0)

    def test_sem_retangulo_da_parede_devolve_none(self):
        from geometria import sobreposicao_vao
        self.assertIsNone(sobreposicao_vao(self._caixa(0, 1, 0, 1, 0, 1), {}))


class TestCobertura(unittest.TestCase):
    """Telhado no SINAPI são DUAS composições: telha e madeiramento.

    Orçar só a telha subestima o telhado; a trama de madeira é item separado.
    """

    def test_ceramica_tem_trama_completa_e_telhamento(self):
        import cobertura
        r = cobertura.receita(100.0, telha="ceramica_portuguesa", aguas=2)
        codigos = [l[1] for l in r["linhas"]]
        self.assertIn("92539", codigos)     # ripas + caibros + terças
        self.assertIn("94195", codigos)     # telha cerâmica portuguesa

    def test_mais_de_duas_aguas_troca_as_duas_composicoes(self):
        import cobertura
        codigos = [l[1] for l in cobertura.receita(100.0, aguas=4)["linhas"]]
        self.assertIn("92540", codigos)
        self.assertIn("94198", codigos)

    def test_fibrocimento_usa_trama_de_tercas_apenas(self):
        import cobertura
        codigos = [l[1] for l in cobertura.receita(100.0,
                                                   telha="fibrocimento")["linhas"]]
        self.assertIn("92543", codigos)     # só terças
        self.assertIn("94210", codigos)

    def test_telha_sem_composicao_recusa(self):
        # PVC, vidro e policarbonato existem no grupo mas não responderam preço
        import cobertura
        with self.assertRaises(ValueError):
            cobertura.receita(100.0, telha="pvc")

    def test_concreto_so_tem_composicao_para_mais_de_duas_aguas(self):
        import cobertura
        with self.assertRaises(ValueError):
            cobertura.receita(100.0, telha="concreto", aguas=2)

    def test_presuncao_de_telha_e_declarada(self):
        import cobertura
        avisos = cobertura.receita(100.0)["avisos"]
        self.assertTrue(any("PRESUNCAO" in a for a in avisos), avisos)
        self.assertTrue(any("inclinação" in a for a in avisos), avisos)


class TestEsquadrias(unittest.TestCase):
    """Porta é kit por UNIDADE; janela é por M². Trocar as duas erra a ordem."""

    def test_porta_e_kit_por_unidade(self):
        import esquadrias
        linha = esquadrias.porta(3)["linhas"][0]
        self.assertEqual(linha[4], "un")
        self.assertEqual(linha[3], 3)
        self.assertEqual(linha[1], "91333")     # frisada popular 80x210

    def test_porta_estreita_usa_kit_de_70(self):
        import esquadrias
        self.assertEqual(esquadrias.porta(1, largura_cm=70)["linhas"][0][1],
                         "91331")

    def test_porta_sem_kit_verificado_recusa(self):
        import esquadrias
        with self.assertRaises(ValueError):
            esquadrias.porta(1, tipo="pivotante")

    def test_janela_e_por_metro_quadrado(self):
        import esquadrias
        linha = esquadrias.janela(10.0)["linhas"][0]
        self.assertEqual(linha[4], "m2")
        self.assertEqual(linha[1], "94570")
        self.assertAlmostEqual(linha[3], 10.0, places=2)

    def test_janela_sem_composicao_recusa(self):
        import esquadrias
        with self.assertRaises(ValueError):
            esquadrias.janela(10.0, tipo="guilhotina")


class TestPiscina(unittest.TestCase):
    """O SINAPI não tem composição de piscina: monta-se de partes."""

    def test_receita_tem_lastro_projetado_e_pastilha(self):
        import piscina
        codigos = [l[1] for l in piscina.receita(30.0)["linhas"]]
        self.assertEqual(codigos, ["95241", "91086", "87244"])

    def test_paredes_presumidas_por_perimetro_quadrado(self):
        import piscina
        r = piscina.receita(25.0, profundidade_m=1.5)
        self.assertAlmostEqual(r["paredes_m2"], 30.0, places=1)   # 4x5x1,5

    def test_pendencia_diz_o_que_nao_entrou(self):
        import piscina
        avisos = " ".join(piscina.receita(30.0)["avisos"])
        self.assertIn("impermeabilizacao", avisos)
        self.assertIn("escavacao", avisos)

    def test_projetado_sem_composicao_recusa(self):
        import piscina
        with self.assertRaises(ValueError):
            piscina.receita(30.0, projetado_cm=15)


class TestArquivoIncompleto(unittest.TestCase):
    """Arquivo que nao chegou inteiro nao pode virar orcamento com veredito verde.

    Antes desta trava, metade de `casa_vaos.ifc` dava 4 paredes, 0 portas,
    0 vaos, **0 BLOQUEIA** e R$ 19.900,94 — contra R$ 43.573,23 do arquivo
    inteiro. O ifcopenshell nao levanta nada ao abrir um IFC truncado: o parser
    para onde o texto acaba e devolve um modelo menor, que e indistinguivel de
    um edificio mais simples. O terminador ISO-10303-21 e o unico sinal.
    """

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)

    def _escrever(self, nome: str, dados: bytes) -> str:
        destino = Path(self.dir.name) / nome
        destino.write_bytes(dados)
        return str(destino)

    def _metade_de_casa_vaos(self) -> str:
        inteiro = (ROOT / "casa_vaos.ifc").read_bytes()
        return self._escrever("meio.ifc", inteiro[: len(inteiro) // 2])

    def test_metade_do_arquivo_e_bloqueada(self):
        out = run("conferencia.py", self._metade_de_casa_vaos())
        self.assertEqual(out.returncode, 2, out.stdout + out.stderr)
        self.assertIn("ARQUIVO_INCOMPLETO", out.stdout)
        self.assertNotIn("Traceback", out.stderr)

    def test_arquivo_vazio_e_bloqueado(self):
        out = run("conferencia.py", self._escrever("vazio.ifc", b""))
        self.assertEqual(out.returncode, 2, out.stdout + out.stderr)
        self.assertIn("ARQUIVO_INCOMPLETO", out.stdout)

    def test_arquivo_inexistente_nao_vira_traceback(self):
        alvo = str(Path(self.dir.name) / "nao_existe.ifc")
        out = run("conferencia.py", alvo)
        self.assertEqual(out.returncode, 2, out.stdout + out.stderr)
        self.assertIn("ARQUIVO_INCOMPLETO", out.stdout)
        self.assertNotIn("Traceback", out.stderr)

    def test_arquivo_integro_continua_passando(self):
        # guarda contra falso positivo: a trava nao pode barrar arquivo bom
        out = run("conferencia.py", "casa_vaos.ifc")
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.assertNotIn("ARQUIVO_INCOMPLETO", out.stdout)

    def test_orcamento_nao_precifica_arquivo_truncado(self):
        out = run("analitico.py", self._metade_de_casa_vaos())
        self.assertEqual(out.returncode, 2, out.stdout + out.stderr)
        self.assertNotIn("custo direto", out.stdout)


class TestVocabularioDeMaterial(unittest.TestCase):
    """O sistema construtivo nao tem codigo no IFC — esta no nome do material.

    `IfcWall.PredefinedType` existe como enum de FUNCAO (SOLIDWALL, PARTITIONING,
    SHEAR, RETAININGWALL), nao de sistema: nao ha CAST_CONCRETE nem MASONRY. Nos
    41 modelos do corpus externo, 0 de 492 paredes tem o atributo preenchido —
    423 com `None` e 69 em IFC2X3, onde o atributo nem existe no schema.

    O que existe de verdade e o vocabulario da biblioteca do exportador, com
    estrutura familia_atributo: `concrete_reinforced_in-situ` contra
    `concrete_reinforced_prefab`. Isso e legivel, e nao e adivinhacao.
    """

    def classificar(self, nome: str) -> tuple[str, bool]:
        import sistemas
        sistema, _nome, aprox = sistemas.classificar([(nome, 20.0)])
        return sistema, aprox

    def test_concrete_reinforced_in_situ_vira_concreto_moldado(self):
        # o nome mais explicito possivel caia em 'desconhecido': a chave era
        # "cast in situ" e a string normalizada e "concrete reinforced in situ"
        self.assertEqual(self.classificar("concrete_reinforced_in-situ")[0],
                         "concreto_moldado")

    def test_pre_moldado_continua_recusando(self):
        # pre-moldado nao tem composicao SINAPI — recusar e a resposta certa
        self.assertEqual(self.classificar("concrete_reinforced_prefab")[0],
                         "desconhecido")

    def test_sand_lime_vira_bloco_declarando_aproximacao(self):
        # "sand-lime" e o nome ingles do silicato de calcio (Kalksandstein)
        sistema, aprox = self.classificar("stone_sand-lime")
        self.assertEqual(sistema, "bloco_concreto")
        self.assertTrue(aprox)

    def test_bloco_de_concreto_estrutural_nao_vira_vedacao(self):
        # o nome natural insere "de concreto" no meio da chave curta "bloco
        # estrutural": caia em bloco_concreto, -14,6% no preco
        self.assertEqual(self.classificar("Bloco de Concreto Estrutural")[0],
                         "estrutural_concreto")

    def test_bloco_de_vedacao_continua_vedacao(self):
        self.assertEqual(self.classificar("Bloco de Concreto 14x19x29")[0],
                         "bloco_concreto")

    def test_alvenaria_estrutural_declara_aproximacao(self):
        # "alvenaria estrutural" sem dizer qual bloco: orca pela composicao
        # estrutural e DECLARA que e aproximacao, em vez de recusar
        sistema, aprox = self.classificar("Alvenaria Estrutural")
        self.assertEqual(sistema, "estrutural_concreto")
        self.assertTrue(aprox)

    def test_placa_de_gesso_vira_drywall(self):
        # nome brasileiro; a chave existente era so "chapa de gesso"
        self.assertEqual(self.classificar("Placa de Gesso")[0], "drywall")

    def test_revestimento_nao_vira_parede(self):
        # "Ceramica" e revestimento, nao alvenaria ceramica; e o gate nao pode
        # transformar reboco em parede
        for nome in ("Cerâmica", "Argamassa", "Reboco", "OSB", "Forro"):
            self.assertEqual(self.classificar(nome)[0], "desconhecido", nome)

    def test_concreto_sozinho_continua_recusando(self):
        # token que nao determina o sistema continua sem preco. E a decisao do
        # D4, e continua valendo: recusar, nao assumir.
        for nome in ("Concreto", "Concreto Armado", "Concreto Usinado"):
            self.assertEqual(self.classificar(nome)[0], "desconhecido", nome)


class TestInfraestrutura(unittest.TestCase):
    """Ponte e rodovia nao sao edificacao — e o sinal pode estar so no nome."""

    def test_laje_de_ponte_sem_a_palavra_road(self):
        # Nos dois modelos do corpus a deteccao so funcionava porque a palavra
        # "road" estava no nome ("bridge road - approach slab"). Sem ela, a
        # laje de ponte virava laje de edificio e recebia concreto, forma e aco.
        import sistemas
        for nome in ("bridge deck", "approach slab", "Bridge Deck",
                     "viaduct girder", "railway abutment"):
            self.assertEqual(sistemas.classificar_laje("", "", nome),
                             "pavimento", nome)

    def test_laje_de_edificacao_nao_vira_pavimento(self):
        # guarda contra falso positivo, inclusive para "deck", que ficou fora
        # da lista de propósito: deck de madeira de area de lazer e laje
        import sistemas
        for nome in ("Laje de piso", "Floor:Finish Floor - Wood",
                     "deck de madeira", "", "Roof:Standing Seam"):
            self.assertEqual(sistemas.classificar_laje("", "", nome), "laje", nome)

    def test_cmu_e_bloco_de_concreto(self):
        # CMU = Concrete Masonry Unit: sigla padrao em projeto americano
        import sistemas
        sistema, aprox = sistemas.classificar_por_tipo(
            "Basic Wall:Party Wall - CMU Residential Unit")
        self.assertEqual(sistema, "bloco_concreto")
        self.assertTrue(aprox)


class TestEspessuraDoNome(unittest.TestCase):
    """Espessura escrita no nome do tipo: texto, nunca medida — mas conferivel.

    O IFC do Duplex declara LENGTHUNIT = METRE e a parede cujo tipo se chama
    "Foundation - Concrete (417mm)" mede 0,417 m = 417,0 mm. Delta 0,0 mm.
    """

    def test_le_milimetros_do_nome(self):
        import conferencia
        for nome, esperado in (
                ("Basic Wall:Foundation - Concrete (417mm)", 417),
                ("Foundation - Concrete (435mm)", 435),
                ("Slab (150 mm)", 150),
                # formato holandes, sem parentese: Revit NL exporta assim
                ("Basic Wall:CL_28_kalkzandsteen_300mm", 300),
                ("Basic Wall:CL_22_hsb_95mm", 95),
                ("Basic Wall:21_WA_Spouwmuur_Kalkzandsteen_270mm_100_70_100", 270),
                ("Parede (12,5mm)", None),       # virgula decimal: nao casa
                ("Basic Wall:42_WA_Tegelwerk_12.5mm", None)):  # ponto decimal
            self.assertEqual(conferencia.espessura_declarada_no_nome(nome),
                             esperado, nome)

    def test_montante_nao_e_espessura_da_parede(self):
        # o parentese tem que fechar logo depois de "mm": "(92mm Stud)" e o
        # montante, nao a parede
        import conferencia
        for nome in ("Basic Wall:Interior - Partition (92mm Stud)",
                     "Basic Wall:Interior - Furring (38 mm Stud)",
                     "Basic Wall:Interior - Plumbing (152mm Stud)"):
            self.assertIsNone(conferencia.espessura_declarada_no_nome(nome), nome)

    def test_nome_sem_milimetros(self):
        import conferencia
        for nome in ("solidwall", "Alvenaria 14x19x29", "", None):
            self.assertIsNone(conferencia.espessura_declarada_no_nome(nome), nome)

    def test_invariante_metro_para_centimetro(self):
        # a junta onde um fator 100 pode entrar sem ninguem ver: geometria em
        # metros, LayerThickness em milimetros, orcamento em centimetros
        from unidades import metros_para_cm, mm_para_cm
        self.assertEqual(metros_para_cm(0.417), 41.7)
        self.assertEqual(mm_para_cm(417), 41.7)
        self.assertEqual(metros_para_cm(0.14), 14.0)

    def test_espessura_bate_com_o_nome_no_modelo_real(self):
        # Duplex vem do corpus de auditoria (fora do repo): roda onde existe
        corpus = (ROOT.parent / "_auditoria_ifc" / "ifcs"
                  / "IFC2X3__Duplex_A_20110907.ifc")
        if not corpus.exists():
            self.skipTest("corpus de auditoria ausente")
        try:
            import ifcopenshell
        except ImportError:                                 # pragma: no cover
            self.skipTest("ifcopenshell ausente")
        import conferencia
        from unidades import escala_do_ifc, metros_para_cm
        m = ifcopenshell.open(str(corpus))
        conferencia._ESCALA_GEOM = escala_do_ifc(m)[0]
        conferencia._cache_esp.clear()
        conferencia._cache_med.clear()
        vistas = 0
        for w in m.by_type("IfcWall"):
            declarado = conferencia.espessura_declarada_no_nome(
                getattr(w, "ObjectType", "") or "")
            if not declarado:
                continue
            esp = conferencia._espessura(w)
            self.assertIsNotNone(esp, getattr(w, "Name", "?"))
            self.assertAlmostEqual(metros_para_cm(esp) * 10, declarado,
                                   delta=0.5, msg=getattr(w, "Name", "?"))
            vistas += 1
        self.assertGreaterEqual(vistas, 4, "esperava as paredes (417mm)/(435mm)")

    def _variante_com_nome(self, nome_tipo: str) -> str:
        """casa_vaos.ifc com o ObjectType da parede frontal trocado."""
        import tempfile
        texto = (ROOT / "casa_vaos.ifc").read_text(encoding="utf-8")
        alvo = "'Parede Frontal',$,$,"
        self.assertIn(alvo, texto, "mudou o formato do IFCWALL do fixture")
        texto = texto.replace(alvo, f"'Parede Frontal',$,'{nome_tipo}',", 1)
        pasta = tempfile.mkdtemp()
        destino = Path(pasta) / "variante.ifc"
        destino.write_text(texto, encoding="utf-8")
        return str(destino)

    def test_gate_acusa_nome_que_contradiz_a_geometria(self):
        # parede de 14 cm com "(250mm)" no nome: uma das duas esta errada
        out = run("conferencia.py", self._variante_com_nome("Alvenaria (250mm)"))
        self.assertIn("ESPESSURA_DIVERGE_DO_NOME", out.stdout, out.stdout)
        self.assertIn("250 mm", out.stdout)

    def test_gate_nao_acusa_quando_nome_e_geometria_concordam(self):
        out = run("conferencia.py", self._variante_com_nome("Alvenaria (140mm)"))
        self.assertNotIn("ESPESSURA_DIVERGE_DO_NOME", out.stdout, out.stdout)


class TestParedeSemGeometria(unittest.TestCase):
    """Gate verde com preco impossivel e falha do gate, na direcao contraria.

    Medido nos 11 modelos YTONG do corpus novo: 30 paredes, todas com
    representacao APENAS "Axis" (curva de 2 pontos, sem area) e nenhuma
    IfcQuantity. O gate dizia "pode orcar" e o orcamento respondia "nao tem
    quantitativo aproveitavel" — a mesma falha que o gate existe para impedir,
    invertida.
    """

    def test_parede_so_axis_sem_qto_e_bloqueada(self):
        alvo = (ROOT.parent / "_auditoria_ifc" / "ifcs_extra"
                / "IFC2X3__YTONG-Kavel_01.ifc")
        if not alvo.exists():
            self.skipTest("corpus extra ausente")
        out = run("conferencia.py", str(alvo))
        self.assertEqual(out.returncode, 2, out.stdout + out.stderr)
        self.assertIn("PAREDE_SEM_GEOMETRIA", out.stdout)

    def test_modelo_com_corpo_nao_e_afetado(self):
        out = run("conferencia.py", "casa_vaos.ifc")
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.assertNotIn("PAREDE_SEM_GEOMETRIA", out.stdout)


if __name__ == "__main__":
    unittest.main(verbosity=2)
