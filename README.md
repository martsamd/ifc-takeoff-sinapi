# IFC takeoff → priced budget (Brazil)

**Quantities and cost from an IFC model, priced with the Brazilian official table (SINAPI), with a gate that refuses to price what the file cannot support.**

Most takeoff scripts answer "how many m² of wall?". The expensive mistake in construction budgeting is not a wrong multiplication — it is a **plausible number computed from a model that was missing something**. A wall priced solid because the door was never linked as an opening looks exactly like a correct budget. So the first module in this pipeline is not a calculator: it is a refusal contract.

![Pipeline](docs/pipeline.png)

Read, IFC → priced budget, no Revit licence required:

- **IFC** from Revit, ArchiCAD or Tekla (plain text, `pip install ifcopenshell`)
- **Gate** — 17 checks, exit code `2` means *do not price this file*
- **Quantities** — measured from the model, declared `IfcQuantity` preferred when it exists
- **Unit prices** — SINAPI per state (27 UFs), cached and dated
- **Budget** — direct cost + BDI, one line per wall type, pendencies printed outside the total

## Why the gate exists

The engine was tested against real exports, not fixtures. Three defects it found in its own output are now pinned by tests:

| what looked right | what was wrong | fix |
|---|---|---|
| floor area from the slab | read the **last** layer (`Concreto`) instead of the first → 0.0 m² on 31 tiled slabs | first layer of the layer set |
| ceiling area | bounding box on an L-shaped ceiling → 695 m² | projection of top faces only → 284 m² |
| slab volume = concrete | the architectural mesh is 47.4 m³ of tile, mortar, gravel and grass; the concrete layer is 20.0 m³ | measure concrete from the structural model, not the architectural one |

None of these raised an exception. All three produced a total that looked like a budget.

A fourth defect was worse than a wrong number: on an IFC2X3 export the conference **did not run at
all**. `by_type("IfcPipeSegment")` raises `RuntimeError` where the entity does not exist in the
schema, and the whole report died before printing anything. A crash is loud — but it also means
every model exported in IFC2X3, which is most Portuguese and Spanish Revit exports, was skipped
without a verdict. Fixed by a schema-tolerant lookup; pinned by
`test_ifc2x3_conference_does_not_crash`.

The same fix exposed a geometry bug underneath: the wall was measured from its `Axis`
representation, a two-point curve with zero area, and the shape object was discarded before its
vertices were read — so the measured wall came out at 0.0 m². It now reads `Body` / `Facetation`
and keeps the shape alive while reading.

A fifth defect was not a wrong number — it was a green verdict on **half a file**. `ifcopenshell`
does not raise on a truncated IFC: the parser stops where the text ends and returns a smaller model,
which for a gate is indistinguishable from a simpler building. `casa_vaos.ifc` cut at 6,182 of
12,364 bytes came out with 4 walls, 0 doors, 0 openings, **0 BLOCK** and **R$ 19,900.94** — against
R$ 43,573.23 for the whole file. The gate now reads the `END-ISO-10303-21` terminator before
measuring anything: a file that does not end in it is refused as `ARQUIVO_INCOMPLETO`, an unreadable
one as `ARQUIVO_ILEGIVEL`, and a missing file no longer prints a traceback. All 41 models of the
external corpus end with the terminator, so the check costs nothing and produces no false positive.

An estimate is a claim made under incomplete information, and the pendencies are the boundary of
that claim. `docs/portfolio/00_pendencies_and_estimate_class.md` makes that case in writing —
estimate classes (AACE 18R-97 and their accuracy ranges), the Brazilian equivalent in NBR 14653,
and four reproducible cases with the pendencies the software itself emitted. The PDF beside it is
the same document as a client-facing deliverable.

## Measured, not claimed

Every number below comes from a command in this repository:

| case | command | result |
|---|---|---|
| 5 walls, 4×14 cm + 1×9 cm | `python execucao.py casa_tipos.ifc` | **1,864 blocks** of 14×19×29 / 9×19×29 |
| same model, priced in SP | `python analitico.py casa_tipos.ifc --uf SP` | **R$ 41,681.91** direct · **R$ 52,102.39** with 25% BDI |
| same model, priced in RJ | `--uf RJ` | **R$ 46,735.90** — the state index alone is **+12.13%** |
| model with a door but no opening | `python conferencia.py casa_completa.ifc` | **exit 2**: `SEM_VOES` — "do not close a price with this file" |
| model with openings linked | `python conferencia.py casa_vaos.ifc` | **exit 0**: safe to price |
| real Revit IFC2x3 house (public sample) | `python validar.py validacao/vivienda/VIVIENDA.ifc` | 107 walls, 585.3 m², 48 openings, 12 storeys, **zero `IfcQuantity`** — everything measured from geometry |
| 385 m² of 20 cm concrete wall in that model | `python analitico.py validacao/vivienda/VIVIENDA.ifc --forcar` | **R$ 77,779.79** for that wall alone — three compositions, not one: concrete `99432` m³ + formwork `102576` m² + steel `92765` kg. Total direct cost is **R$ 105,153.21**, the difference being 12 door kits and 33.80 m² of window. `--edificacao multifamiliar` (99435/102573) gives **R$ 78,964.29** for the same wall |
| roof, doors and windows on the Duplex | `python analitico.py IFC2X3__Duplex_A_20110907.ifc --forcar` | 132.93 m² of roof = **two** compositions (trama `92539` + telha `94195`), 14 door kits `91333` and 65.94 m² of window `94570` |
| architectural vs structural export of one project | `python estrutura_geom.py` on both | same concrete to **1.0% on slabs, 5.3% on columns** |
| hydraulics, two exports of one network | `python hidraulica.py engenhaBIM-HIDRO-001.ifc` — **project export, not in this repo** | **405.5 m** of pipe in 280 segments; the declared diameter in one of the files was **30.48× the measured one** |

The cross-discipline agreement is the validation: architecture and structure were exported by different people, measured independently, and landed within a few percent — which is what you show when no human budget exists to compare against.

## Quickstart

```bash
pip install -r requirements.txt

# 1. can this file be priced at all?
python conferencia.py casa_vaos.ifc          # exit 0 = yes, exit 2 = no
python conferencia.py casa_completa.ifc      # exit 2: openings not linked

# 2. quantities and cost
python analitico.py casa_tipos.ifc --uf SP --bdi 25
python execucao.py casa_tipos.ifc            # blocks, courses, lintels, per-block plan

# 3. tests (72 cases, ~21 s, no network needed)
python -m unittest discover -s tests -v

# 4. web service: upload IFC, get a priced PDF (the gate runs before the price)
python servico/app.py            # http://127.0.0.1:8000
```

## Modules

| module | responsibility |
|---|---|
| `conferencia.py` | the gate: 17 checks with `BLOCK` / `ALERT` / `OK` and an exit code |
| `unidades.py`, `geometria.py` | file units decided by measurement; walls measured on their own axis (SVD), never on the bounding box |
| `extrator.py`, `estrutura_geom.py` | quantities; concrete by closed-mesh divergence with welded vertices and dedupe by volume + centroid |
| `alvenaria.py` | wall decomposition: block, mortar, grout, lintel channel, steel, plaster |
| `acabamentos.py`, `hidraulica.py` | floor / ceiling / glazing from slab layers and coverings; pipe metres by diameter |
| `sistemas.py`, `concreto.py` | wall system from material + thickness (ceramic, concrete block, structural, AAC, drywall); concrete walls priced as a composed recipe |
| `precos.py` | SINAPI per state, local cache, dated snapshot |
| `analitico.py`, `orcamento.py` | budget: one line per wall type, BDI, pendencies outside the total |
| `execucao.py`, `execucao_view.py` | site instruction: courses with running bond, lintels per NBR 6118 anchorage, numbered SVG plan |
| `ficha.py`, `validar.py` | what the model carries vs what the user must supply; validation protocol on a real project |
| `servico/app.py` | FastAPI + fpdf2: upload → conference → budget → PDF |

## Honest limitations

- **Not a design.** Feasibility-grade quantities and cost (±25%). Sizing, reinforcement and the engineering signature stay with the engineer.
- **Doors and windows are priced now, roofs too.** Doors are SINAPI **kits per unit** (`91330`–`91337`, hinges, lock and frame included) — multiplying a door's area by a kit price would be a number without meaning. Windows are per m² (`94569`, `94570`, `94572`, `94573`, `100674`), glazing included. Roofs are **two** compositions, never one: timber trama (`92539`/`92540`/`92543`/`92544`) plus the tiles (`94195`, `94198`, `94201`, `94204`, `94192`, `94207`, `94210`, `94213`, `94216`, `94218`). Pools have no SINAPI composition at all — the engine assembles one from parts (`95241` lastro, `91086`/`91087` concrete projected, `87244` pastilha) and prints what did not enter: excavation, waterproofing, coping, plant room.
- **Tile type and number of águas are not in the IFC.** A model gives geometry, not specification. Without `--telha` and `--aguas` the engine prices ceramic Portuguese, 2 águas, and prints that it presumed. Tiles the group has but the price base did not answer for — French/Roman ceramic, glass, PVC, polycarbonate — refuse instead of falling back to another tile.
- **Rebar is a rate** (kg/m³ by element type), not a takeoff. Where `IfcReinforcingBar` exists it is a sample: 122 drawn bars weighed 164 kg against 6,133 kg from the rate for the same 68 m³.
- **Units are read, not assumed.** `LENGTHUNIT`, `AREAUNIT` and `VOLUMEUNIT` are separate declarations and are handled separately — reading the length and squaring it works by accident in a metre file and is off by 10⁶ in a millimetre one. Where a unit is not declared the engine says so and falls back to a physical plausibility test (volume / area = thickness, 2 cm to 2 m; volume / length = section) instead of guessing. This is not paranoia: three public Revit IFC4 exports declare `CUBIC_METRE` and write the volume **in litres** — read literally, a 5-wall sample house priced at R$ 165,271,883.71 with a green verdict. It now prices at R$ 165,272.02 and prints `VOLUME CONVERTIDO` in the pendencies.
- **Concrete walls carry the norm minimum, not the design.** The SINAPI has no wall-per-m² composition, so the engine composes one: concrete (m³), formwork (m², two faces), steel (kg). Steel comes from ABNT NBR 16055:2022 §17.3.1 — 0.09% vertical + 0.15% horizontal, 66% of that up to two storeys = **18.84 kg/m³** (12.43 on low-rise), 25.90 with double-face. A real design is usually heavier, so the number is a floor, and it is printed in the pendencies. Finish (estucamento) is a separate SINAPI group and is not included.
- **Hydraulics are measured, not priced** — the engine has no pipe or fixture composition, so it reports metres per diameter for quoting.
- **SINAPI prices are a dated snapshot** — `precos_snapshot.csv` (06/2026, 8 states, 60 rows) is
  versioned so the tests run offline; any code outside it is fetched from sinapi.eng.br and cached
  locally. Refresh by deleting `precos_cache.db`.
- **Tested on houses and one mid-size project**, not on industrial or infrastructure models.
- Quantity sets are missing from most exports (CoordinationView and several IFC4 writers). The engine measures from geometry when they are absent — which works, but is not what the author declared in the model.

## License

Published for evaluation and portfolio purposes. The pricing engine is used commercially in a takeoff service; reuse of the engine in a commercial product requires written permission. To release it under a permissive licence, add the `LICENSE` file of your choice — the code has no third-party dependencies beyond the ones in `requirements.txt`.

Sample models in `validacao/` come from public sources and are used here for validation only. Models larger than 2 MB are excluded from the repository on purpose; `validar.py` and `_variantes.py` regenerate what they need.
