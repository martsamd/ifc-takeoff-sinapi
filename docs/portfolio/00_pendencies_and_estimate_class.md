# Declared Pendencies and Estimate Class

### What each estimate covers — and what it explicitly does not

An estimate is a claim about a project made under incomplete information. The
number alone is worth very little: anyone can multiply areas by unit prices.
What separates a professional estimate from a spreadsheet is the **boundary of
the claim** — the written statement of what the number excludes, which
assumptions it rests on, and how much it can move.

The market already names that boundary. **AACE International Recommended
Practice 18R-97** classifies estimates 1 to 5, and each class carries an
expected accuracy range. A professional estimate declares its class; an amateur
one lets the client assume the best case.

| Class | Design complete | Expected accuracy | Typical use |
|---|---|---|---|
| **5** | 0 – 2 % | −20 % / −50 % to +30 % / +100 % | screening, order of magnitude |
| **4** | 1 – 15 % | −15 % / −30 % to +20 % / +50 % | feasibility, concept comparison |
| **3** | 10 – 40 % | −10 % / −20 % to +10 % / +30 % | budget authorisation |
| **2** | 30 – 75 % | −5 % / −15 % to +5 % / +20 % | tender control |
| **1** | 65 – 100 % | −3 % / −10 % to +3 % / +15 % | definitive, from detailed design |

In Brazil the same discipline appears in **NBR 14653** (asset valuation), which
requires the report to declare its *grau de fundamentação* and *grau de
precisão* — the foundation and the precision of the result. Same idea, another
vocabulary.

The four cases below were produced by an IFC-based takeoff engine written for
this purpose. Every number is reproducible from the model, and every pendency
below was emitted by the software, not written afterwards by hand.

---

## Case 1 — Residential villa, IFC2X3 export, 12 storeys

**Model:** `VIVIENDA.ifc` — IFC2X3, 12 storeys, no `IfcElementQuantity` at all.

| Measured | Value |
|---|---|
| Walls | 107 (10 wall types) |
| Gross wall area | 585.32 m² |
| Openings | 49 openings — 86.61 m² |
| Net wall area | 498.71 m² |
| Slabs | 39 |
| Quantities declared in the file | **0** |

**Method.** With no declared quantities, every area is measured from the
element geometry: the wall axis comes from the principal component of its
vertices (SVD), so a diagonal wall is not measured by its bounding box. Wall
thickness comes from the material layer set when present, from geometry when
not.

**Budget (SINAPI SP 06/2026, 25 % BDI):** R$ 98,916.73 direct →
**R$ 123,645.91** with BDI.

**Declared pendencies**

- **Structure not priced.** 39 concrete slabs carry no volume in the file.
  Concrete, formwork and rebar all derive from volume; without it the structure
  would cost R$ 0.00 and the total would close as if complete.
- **14 walls have no `IfcMaterialLayerSet`.** Thickness is taken from geometry
  and the block type is assumed (9, 14 or 19 cm changes the block count per m²).
- **32.1 m² of wall coating were modelled as walls** (1 cm and 2 cm "walls") and
  are not priced as masonry.

**Estimate class: 4** — architectural takeoff only, structure explicitly
excluded.

---

## Case 2 — Architectural model, IFC4

**Model:** `engenhaBIM-ARQ-001.ifc` — IFC4, 27 rooms, zero `IfcQuantity`.

| Measured | Value |
|---|---|
| Walls | 101 (9 wall types) |
| Gross wall area | 857.22 m² |
| Openings | 49 — 89.33 m² |
| Net wall area | 767.89 m² |
| Floor finish area | 331.00 m² |
| Ceiling | 284.45 m² (17 panels) |
| Tempered glass, 10 mm | 40.39 m² (30 panels) |
| Floor screed | 4.68 m³ |

**Method.** Masonry is priced by wall type, never as a single average line:
a 14 cm external wall and a 9 cm partition have a different block, a different
unit price and a different finish. Lintels are generated per opening (span plus
two 30 cm bearings) and priced as concrete, formwork and rebar. Floor finishes
are selected by **room area band**, because the SINAPI compositions for ceramic
tiling are priced by band (< 5 m², 5–10 m², > 10 m²) and not by tile size alone.

**Budget (SINAPI SP 06/2026, 25 % BDI):**

| Package | Direct | With BDI |
|---|---|---|
| Masonry, render, lintels | R$ 156,391.53 | R$ 195,489.41 |
| Finishes (floor, screed, ceiling, glass) | R$ 68,197.66 | R$ 85,247.07 |
| **Combined** | **R$ 224,589.19** | **R$ 280,736.48** |

**Declared pendencies**

- **Structure not priced.** 162 concrete elements (slabs, beams, columns) carry
  no quantity in the architectural file.
- **3 of 101 walls have no material layer set** — thickness from geometry, block
  assumed.
- **Two floors labelled "PO" (porcelain) were priced as ceramic.** The
  composition is different and ceramic is roughly half the price. Flagged, not
  guessed.
- **Five timber-brise curtain walls** (45 mullion profiles, zero glass panel)
  have no composition in the price table — the structure is measured, the panel
  does not exist.
- **Timber deck (33.6 m²)** has no mapped composition.
- **80 × 80 tile priced as 60 × 60** — the 80 × 80 plate is outside the SINAPI
  table and was substituted with the closest one, and says so.

**Estimate class: 3** — architectural scope measured from a coordinated model,
structure excluded.

---

## Case 3 — Structural model, IFC4

**Model:** `engenhaBIM-EST-001.ifc` — measured entirely from geometry.

| Element | Count | Volume |
|---|---|---|
| Beams | 45 | 18.96 m³ |
| Columns | 40 | 7.55 m³ |
| Slabs | 69 | 41.64 m³ |
| **Total** | **154** | **68.15 m³** |

**Method.** 154 elements, 154 measured, 0 rejected. Duplicate slabs are
detected by volume *and* centroid, not by volume alone — discarding by volume
removed 13 of 39 slabs and understated the concrete.

**Declared pendencies**

- **Rebar is not complete in the model.** The drawn reinforcement is 122 bars =
  **164 kg**, against **6,133 kg** required by the design steel rate — 2.7 % of
  the real quantity. The steel line is therefore priced from the rate, and says
  so; pricing the drawn bars would understate steel by a factor of 37.
- **Concrete and formwork only** — no foundations, no roof structure.

**Estimate class: 3** for concrete and formwork; **class 5** for reinforcement
until a complete bar schedule is issued.

---

## Case 4 — Sanitary installation, IFC4 — quantity only, unpriced

**Model:** `engenhaBIM-HIDRO-001.ifc`

| Diameter | Segments | Length |
|---|---|---|
| 20 mm (3/4") | 149 | 164.5 m |
| 100 mm (4") | 31 | 109.5 m |
| 40 mm (1.1/2") | 44 | 65.3 m |
| 50 mm (2") | 38 | 36.7 m |
| 75 mm (3") | 4 | 15.2 m |
| 25 mm (1") | 12 | 9.9 m |
| 150 mm (6") | 1 | 3.2 m |
| 32 mm (1.1/4") | 1 | 1.2 m |
| **Total** | **280** | **405.5 m** |

Pieces: 178 fittings, 17 valves, 46 sanitary fixtures.

**Method.** Pipe diameter comes from the geometry (SVD on the cylinder axis),
never from the `InnerDiameter` attribute — in this file the declared diameter is
**30.48× the measured one** (3/4" appears as 609.6 mm). Length is
`√(dx² + dy² + dz² − d²)`, so an inclined pipe is not measured as its bounding
box.

**Declared pendencies**

- **No price at all.** There is no sanitary installation composition in the
  price table. This case delivers a **quantity for quotation**, not a budget.

**Estimate class: none** — not an estimate.

---

## Why the pendencies are the point

The engine that produced these numbers has one rule: **missing data never
becomes zero.** It becomes a block or a written pendency. Each of the following
gates runs *before* the budget is produced, and each one was written after a
real failure:

| Gate | What it catches |
|---|---|
| `NADA_ORCAVEL` | no wall, slab, column or beam — the total would be R$ 0.00 |
| `SO_INSTALACOES` | a hydraulic/HVAC model with pipes and fixtures but no building elements |
| `SEM_VOES` | openings not modelled — walls priced solid and lintels vanish |
| `ESTRUTURA_SEM_VOLUME` | concrete elements with no volume — structure priced at zero |
| `PAVIMENTOS_SEM_LAJE` | storeys with no slab — a floor disappears from the budget |
| `PAREDE_SEM_TIPO` | wall with no material layer — thickness and block assumed, declared |

A client does not need an estimator who can multiply. They need someone who can
tell them, before they ask, what the price they are about to sign does not
include.
