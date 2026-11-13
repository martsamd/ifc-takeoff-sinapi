"""Smoke tests: the pipeline against the sample models that ship with the repo.

Each case asserts a number that was measured on this machine, not a range and not
"it runs". If a refactor changes the block count or the price index, the test fails.

    python -m unittest discover -s tests -v
"""

from __future__ import annotations

import re
import subprocess
import sys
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
        self.assertAlmostEqual(sp_cost, 41681.91, places=2)
        self.assertAlmostEqual(rj_cost, 46735.90, places=2)
        # SINAPI RJ is ~12% above SP for the same model: a single national price
        # would be wrong in both states.
        self.assertAlmostEqual(rj_cost / sp_cost, 1.1213, places=3)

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
        self.assertAlmostEqual(direto, 77779.79, places=2)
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


if __name__ == "__main__":
    unittest.main(verbosity=2)
