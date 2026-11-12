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

        self.assertAlmostEqual(sp_cost, 42179.53, places=2)
        self.assertAlmostEqual(rj_cost, 47270.98, places=2)
        # SINAPI RJ is ~12% above SP for the same model: a single national price
        # would be wrong in both states.
        self.assertAlmostEqual(rj_cost / sp_cost, 1.1207, places=3)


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
        out = run("analitico.py", str(self.VIVIENDA), timeout=600)
        self.assertEqual(out.returncode, 0, out.stderr[-1200:])
        direto = brl(re.search(r"custo direto R\$ ([\d.,]+)", out.stdout).group(1))
        self.assertAlmostEqual(direto, 98916.73, places=2)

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


if __name__ == "__main__":
    unittest.main(verbosity=2)
