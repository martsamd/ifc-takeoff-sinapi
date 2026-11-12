"""Gera o PDF do portfolio a partir dos numeros medidos no motor."""
from pathlib import Path
from fpdf import FPDF

SAIDA = Path(__file__).parent / "00_pendencies_and_estimate_class.pdf"
FONTE = Path(r"C:\Windows\Fonts\segoeui.ttf")
NEGRITO = Path(r"C:\Windows\Fonts\segoeuib.ttf")

INK = (26, 26, 26)
CINZA = (110, 110, 110)
LINHA = (200, 200, 200)
ACC = (17, 88, 148)


class Doc(FPDF):
    def header(self):
        if self.page_no() == 1:
            return
        self.set_font("ui", "", 7.5)
        self.set_text_color(*CINZA)
        self.cell(0, 6, "Declared Pendencies and Estimate Class", align="L")
        self.cell(0, 6, "IFC takeoff / SINAPI", align="R")
        self.ln(8)
        self.set_draw_color(*LINHA)
        self.line(self.l_margin, self.get_y(), self.w - self.r_margin, self.get_y())
        self.ln(2)

    def footer(self):
        self.set_y(-12)
        self.set_font("ui", "", 7.5)
        self.set_text_color(*CINZA)
        self.cell(0, 6, f"{self.page_no()}", align="C")


pdf = Doc(format="A4")
pdf.set_margins(20, 18, 20)
pdf.set_auto_page_break(True, margin=18)
pdf.add_font("ui", "", str(FONTE))
pdf.add_font("ui", "B", str(NEGRITO))
pdf.add_page()


def h1(t):
    pdf.set_font("ui", "B", 19)
    pdf.set_text_color(*INK)
    pdf.multi_cell(0, 9, t)
    pdf.ln(1)


def h2(t):
    if pdf.get_y() > pdf.page_break_trigger - 45:      # nao deixar titulo orfao
        pdf.add_page()
    pdf.ln(5)
    pdf.set_font("ui", "B", 13)
    pdf.set_text_color(*ACC)
    pdf.multi_cell(0, 7, t)
    pdf.ln(1.5)


def sub(t):
    pdf.set_font("ui", "", 10)
    pdf.set_text_color(*CINZA)
    pdf.multi_cell(0, 5.4, t)
    pdf.ln(2)


def p(t, size=9.6):
    pdf.set_font("ui", "", size)
    pdf.set_text_color(*INK)
    pdf.multi_cell(0, 5.1, t)
    pdf.ln(1.6)


def bullet(t):
    pdf.set_font("ui", "", 9.3)
    pdf.set_text_color(*INK)
    x = pdf.get_x()
    pdf.set_x(x + 3)
    pdf.cell(4, 5.0, "\u2022")
    pdf.multi_cell(0, 5.0, t)
    pdf.set_x(x)
    pdf.ln(0.6)


def table(headers, rows, widths, aligns=None):
    aligns = aligns or ["L"] * len(headers)
    pdf.set_font("ui", "B", 8.2)
    pdf.set_text_color(*CINZA)
    for h, w, a in zip(headers, widths, aligns):
        pdf.cell(w, 5.6, h, align=a)
    pdf.ln(5.8)
    pdf.set_draw_color(*LINHA)
    pdf.line(pdf.l_margin, pdf.get_y(), pdf.w - pdf.r_margin, pdf.get_y())
    pdf.ln(1.2)
    pdf.set_text_color(*INK)
    for r in rows:
        bold = str(r[0]).startswith("**")
        pdf.set_font("ui", "B" if bold else "", 8.9)
        for v, w, a in zip(r, widths, aligns):
            txt = str(v).replace("**", "")
            pdf.cell(w, 5.2, txt, align=a)
        pdf.ln(5.2)
    pdf.ln(2)


def pend(titulo, itens):
    if pdf.get_y() > pdf.page_break_trigger - 38:      # nao deixar titulo orfao
        pdf.add_page()
    pdf.set_font("ui", "B", 9.6)
    pdf.set_text_color(*INK)
    pdf.multi_cell(0, 5.4, titulo)
    pdf.ln(1)
    for i in itens:
        bullet(i)
    pdf.ln(1.5)


# ── capa ────────────────────────────────────────────────────────────────────
h1("Declared Pendencies and Estimate Class")
sub("What each estimate covers \u2014 and what it explicitly does not")

p("An estimate is a claim about a project made under incomplete information. "
  "The number alone is worth very little: anyone can multiply areas by unit "
  "prices. What separates a professional estimate from a spreadsheet is the "
  "boundary of the claim \u2014 the written statement of what the number excludes, "
  "which assumptions it rests on, and how much it can move.")

p("The market already names that boundary. AACE International Recommended "
  "Practice 18R-97 classifies estimates 1 to 5, and each class carries an "
  "expected accuracy range. A professional estimate declares its class; an "
  "amateur one lets the client assume the best case.")

table(["Class", "Design complete", "Expected accuracy", "Typical use"],
      [["5", "0 \u2013 2 %", "\u221220 / \u221250 % to +30 / +100 %", "order of magnitude"],
       ["4", "1 \u2013 15 %", "\u221215 / \u221230 % to +20 / +50 %", "feasibility"],
       ["3", "10 \u2013 40 %", "\u221210 / \u221220 % to +10 / +30 %", "budget authorisation"],
       ["2", "30 \u2013 75 %", "\u22125 / \u221215 % to +5 / +20 %", "tender control"],
       ["1", "65 \u2013 100 %", "\u22123 / \u221210 % to +3 / +15 %", "definitive"]],
      [14, 30, 66, 50], ["L", "L", "L", "L"])

p("In Brazil the same discipline appears in NBR 14653 (asset valuation), which "
  "requires the report to declare its grau de fundamenta\u00e7\u00e3o and grau de "
  "precis\u00e3o \u2014 foundation and precision. Same idea, another vocabulary.")

p("The four cases below were produced by an IFC-based takeoff engine written for "
  "this purpose. Every number is reproducible from the model, and every pendency "
  "was emitted by the software, not written afterwards by hand.")

# ── caso 1 ──────────────────────────────────────────────────────────────────
h2("Case 1 \u2014 Residential villa, IFC2X3 export, 12 storeys")
p("Model: VIVIENDA.ifc \u2014 IFC2X3, 12 storeys, no IfcElementQuantity at all.", 9.0)
table(["Measured", "Value"],
      [["Walls", "107 (10 wall types)"],
       ["Gross wall area", "585.32 m\u00b2"],
       ["Openings", "49 \u2014 86.61 m\u00b2"],
       ["Net wall area", "498.71 m\u00b2"],
       ["Slabs", "39"],
       ["Quantities declared in the file", "0"]],
      [70, 60])

p("Method. With no declared quantities, every area is measured from the element "
  "geometry: the wall axis comes from the principal component of its vertices "
  "(SVD), so a diagonal wall is not measured by its bounding box. Wall thickness "
  "comes from the material layer set when present, from geometry when not.")
p("Budget (SINAPI SP 06/2026, 25 % BDI): R$ 98,916.73 direct \u2192 "
  "R$ 123,645.91 with BDI.")

pend("Declared pendencies", [
    "Structure not priced. 39 concrete slabs carry no volume in the file. Concrete, "
    "formwork and rebar all derive from volume; without it the structure would cost "
    "R$ 0.00 and the total would close as if complete.",
    "14 walls have no IfcMaterialLayerSet. Thickness is taken from geometry and the "
    "block type is assumed \u2014 9, 14 or 19 cm changes the block count per m\u00b2.",
    "32.1 m\u00b2 of wall coating were modelled as walls (1 cm and 2 cm \u201cwalls\u201d) and are "
    "not priced as masonry.",
])
p("Estimate class: 4 \u2014 architectural takeoff only, structure explicitly excluded.")

# ── caso 2 ──────────────────────────────────────────────────────────────────
pdf.add_page()
h2("Case 2 \u2014 Architectural model, IFC4")
p("Model: engenhaBIM-ARQ-001.ifc \u2014 IFC4, 27 rooms, zero IfcQuantity.", 9.0)
table(["Measured", "Value"],
      [["Walls", "101 (9 wall types)"],
       ["Gross wall area", "857.22 m\u00b2"],
       ["Openings", "49 \u2014 89.33 m\u00b2"],
       ["Net wall area", "767.89 m\u00b2"],
       ["Floor finish area", "331.00 m\u00b2"],
       ["Ceiling", "284.45 m\u00b2 (17 panels)"],
       ["Tempered glass, 10 mm", "40.39 m\u00b2 (30 panels)"],
       ["Floor screed", "4.68 m\u00b3"]],
      [70, 60])

p("Method. Masonry is priced by wall type, never as a single average line: a "
  "14 cm external wall and a 9 cm partition have a different block, unit price and "
  "finish. Lintels are generated per opening (span plus two 30 cm bearings) and "
  "priced as concrete, formwork and rebar. Floor finishes are selected by room area "
  "band, because the SINAPI ceramic compositions are priced by band (< 5 m\u00b2, "
  "5\u201310 m\u00b2, > 10 m\u00b2) and not by tile size alone.")

table(["Package", "Direct", "With BDI"],
      [["Masonry, render, lintels", "R$ 156,391.53", "R$ 195,489.41"],
       ["Finishes (floor, screed, ceiling, glass)", "R$ 68,197.66", "R$ 85,247.07"],
       ["**Combined**", "**R$ 224,589.19**", "**R$ 280,736.48**"]],
      [80, 35, 35], ["L", "R", "R"])

pend("Declared pendencies", [
    "Structure not priced. 162 concrete elements (slabs, beams, columns) carry no "
    "quantity in the architectural file.",
    "3 of 101 walls have no material layer set \u2014 thickness from geometry, block assumed.",
    "Two floors labelled \u201cPO\u201d (porcelain) were priced as ceramic. The composition "
    "differs and ceramic is roughly half the price. Flagged, not guessed.",
    "Five timber-brise curtain walls (45 mullion profiles, zero glass panel) have no "
    "composition in the price table \u2014 the structure is measured, the panel does not exist.",
    "Timber deck (33.6 m\u00b2) has no mapped composition.",
    "80 \u00d7 80 tile priced as 60 \u00d7 60 \u2014 the 80 \u00d7 80 plate is outside the SINAPI table and "
    "was substituted with the closest one, and says so.",
])
p("Estimate class: 3 \u2014 architectural scope measured from a coordinated model, "
  "structure excluded.")

# ── caso 3 ──────────────────────────────────────────────────────────────────
h2("Case 3 \u2014 Structural model, IFC4")
p("Model: engenhaBIM-EST-001.ifc \u2014 measured entirely from geometry.", 9.0)
table(["Element", "Count", "Volume"],
      [["Beams", "45", "18.96 m\u00b3"],
       ["Columns", "40", "7.55 m\u00b3"],
       ["Slabs", "69", "41.64 m\u00b3"],
       ["**Total**", "**154**", "**68.15 m\u00b3**"]],
      [70, 30, 35], ["L", "R", "R"])

p("Method. 154 elements, 154 measured, 0 rejected. Duplicate slabs are detected by "
  "volume and centroid, not by volume alone \u2014 discarding by volume removed 13 of "
  "39 slabs and understated the concrete.")

pend("Declared pendencies", [
    "Rebar is not complete in the model. The drawn reinforcement is 122 bars = "
    "164 kg, against 6,133 kg required by the design steel rate \u2014 2.7 % of the real "
    "quantity. The steel line is priced from the rate and says so; pricing the drawn "
    "bars would understate steel by a factor of 37.",
    "Concrete and formwork only \u2014 no foundations, no roof structure.",
])
p("Estimate class: 3 for concrete and formwork; class 5 for reinforcement until a "
  "complete bar schedule is issued.")

# ── caso 4 ──────────────────────────────────────────────────────────────────
h2("Case 4 \u2014 Sanitary installation, IFC4 \u2014 quantity only, unpriced")
p("Model: engenhaBIM-HIDRO-001.ifc", 9.0)
table(["Diameter", "Segments", "Length"],
      [["20 mm (3/4\")", "149", "164.5 m"],
       ["100 mm (4\")", "31", "109.5 m"],
       ["40 mm (1.1/2\")", "44", "65.3 m"],
       ["50 mm (2\")", "38", "36.7 m"],
       ["75 mm (3\")", "4", "15.2 m"],
       ["25 mm (1\")", "12", "9.9 m"],
       ["150 mm (6\")", "1", "3.2 m"],
       ["32 mm (1.1/4\")", "1", "1.2 m"],
       ["**Total**", "**280**", "**405.5 m**"]],
      [60, 30, 35], ["L", "R", "R"])

p("Pieces: 178 fittings, 17 valves, 46 sanitary fixtures.")
p("Method. Pipe diameter comes from the geometry (SVD on the cylinder axis), never "
  "from the InnerDiameter attribute \u2014 in this file the declared diameter is 30.48\u00d7 "
  "the measured one (3/4\" appears as 609.6 mm). Length is "
  "\u221a(dx\u00b2 + dy\u00b2 + dz\u00b2 \u2212 d\u00b2), so an inclined pipe is not measured as its "
  "bounding box.")

pend("Declared pendency", [
    "No price at all. There is no sanitary installation composition in the price "
    "table. This case delivers a quantity for quotation, not a budget.",
])
p("Estimate class: none \u2014 not an estimate.")

# ── fecho ───────────────────────────────────────────────────────────────────
h2("Why the pendencies are the point")
p("The engine that produced these numbers has one rule: missing data never becomes "
  "zero. It becomes a block or a written pendency. Each gate below runs before the "
  "budget is produced, and each was written after a real failure.")

table(["Gate", "What it catches"],
      [["NADA_ORCAVEL", "no wall, slab, column or beam \u2014 the total would be R$ 0.00"],
       ["SO_INSTALACOES", "hydraulic/HVAC model with pipes and fixtures but no building elements"],
       ["SEM_VOES", "openings not modelled \u2014 walls priced solid and lintels vanish"],
       ["ESTRUTURA_SEM_VOLUME", "concrete elements with no volume \u2014 structure priced at zero"],
       ["PAVIMENTOS_SEM_LAJE", "storeys with no slab \u2014 a floor disappears from the budget"],
       ["PAREDE_SEM_TIPO", "wall with no material layer \u2014 thickness and block assumed, declared"]],
      [46, 104])

p("A client does not need an estimator who can multiply. They need someone who can "
  "tell them, before they ask, what the price they are about to sign does not include.")

pdf.output(str(SAIDA))
print("ok", SAIDA, round(SAIDA.stat().st_size / 1024), "KB")
