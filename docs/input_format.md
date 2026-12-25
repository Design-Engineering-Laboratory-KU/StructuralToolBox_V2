# Input text format (Structural Toolbox)

Comma-separated text files (`.dat`, `.stb`, etc.) for 3D linear static frame analysis.  
The GUI editor, `stb solve`, and `stb validate` all use the same parser (`ReadLines` in `classes/io.py`).

## General rules

- One record per line; fields separated by **commas** (`,`).
- Lines starting with `#` are comments and ignored.
- Blank lines are ignored.
- **First column is always a 4-character uppercase record type** (e.g. `MATE`, `WWLL`).
- **Data columns are positional numbers or minimal text** — do not use `KEY=value` syntax.
- **Enumerated values use integer codes** (documented in comment headers and below).
- Each record group in a file starts with `# ---` comment lines describing the columns.
- **Use explicit load keywords** — see [Loads](#loads) below.
- Define materials and sections before elements that reference them; define nodes before elements.

### Unknown record names

A line whose first column is not one of the record names of this document is
**skipped, with a warning**: `stb solve` and `stb validate` print
`Warning: Unknown record 'XXXX' on line N: ignored.`, and the GUI lists it
under `[Warnings]` in the text at the lower left. The analysis still runs, so
read the warning: a misspelt record means that its loads or members are
missing from the model.

The usual case is **`LOAD`**, which is not a record. It does not mean “point,
line, or area”:

| Intent | Use |
|--------|-----|
| Point load (force/moment at a node) | **`PLOD`** |
| Distributed load on a member | **`ELOD`** |
| Point load inside a member | **`EPLD`** |
| Pressure on a panel bounded by members | **`ALOD`** |
| Pressure on shell elements | **`SLOD`** |
| Self-weight / gravity direction | **`GLOD`** |

Old files may still contain `LOAD` lines; they are skipped with the warning above. Replace them with `PLOD` if you need those point loads.

---

## Units (input)

| Quantity | Input unit | Notes |
|----------|------------|--------|
| Node coordinates | m | |
| Material E, G, Fy | N/mm² | Converted internally to N/m² |
| Material γ (Gamma) | kN/m³ | Converted to N/m³ |
| Section dimensions | mm | Converted to m |
| Point loads (PLOD) | kN, kNm | |
| Member loads (ELOD) | kN/m | |
| Member point loads (EPLD) | kN | |
| Area loads (ALOD) | kN/m² | |
| Shell surface loads (SLOD) | kN/m² | |
| Plate thickness (PSEC, PLAY) | mm | Converted to m |
| Plate material moduli (PMAT) | N/mm² | Converted internally to N/m² |
| Gravity (GLOD) | m/s² | Components gx, gy, gz |
| Nodal mass (NMAS) | t | 1 t = 1000 kg; eigenvalue analysis only |
| EJNT spring values | kNm/rad | Optional; blank = default rigid offsets |
| Element beta (ELEM) | degrees | |
| Diaphragm material Ex, Ey, Gxy | N/mm² | Converted internally to N/m² |
| Diaphragm thickness T | mm | Converted internally to m |
| Diaphragm material axis THETA | degrees | In-plane angle from each membrane element local x axis |

Load case IDs (`LC`) are integers you choose (e.g. `0`, `1`, `2`). Every load record must include an `LC` field.

---

## Geometry and properties

### `MATE` — material

```
MATE, ID, NAME, E, G, Gamma, Alpha, Fy
```

| Field | Unit | Description |
|-------|------|-------------|
| E, G | N/mm² | Young’s modulus, shear modulus |
| Gamma | kN/m³ | Weight density |
| Alpha | — | Thermal expansion coefficient |
| Fy | N/mm² | Yield stress (stored; linear analysis) |

---

### `SECT` — cross-section

```
SECT, ID, NAME, MAT_ID, TYPE, DIM1, DIM2, ...
```

| TYPE | Shape | Dimensions (mm) |
|------|--------|-----------------|
| 0 | Rectangle | B, H |
| 1 | Circle | D |
| 2 | I-section | H, B, tw, tf |
| 3 | CHS (tube) | D, t |
| 4 | RHS | H, B, tw, tf (or H, B, t for one thickness) |

`MAT_ID` must refer to an existing `MATE` record.

---

### `NODE` — node

```
NODE, ID, X, Y, Z
```

Coordinates in **metres**. Optional trailing `*` in some GUI exports is ignored by the parser if present after the Z value (see legacy files).

---

### `ELEM` — frame element (straight member)

```
ELEM, ID, NODE_I, NODE_J, SEC_ID, BETA
```

- Connects two nodes with a 1D frame element.
- `BETA` (degrees): section rotation about the member axis; default `0` if omitted.

---

### `EJNT` — element end releases / springs (optional)

```
EJNT, ELEM_ID, Ryi, Rzi, Ryj, Rzj[, Ni, Nj]
```

| Field | Unit | Description |
|-------|------|-------------|
| Ryi, Rzi, Ryj, Rzj | kNm/rad | Rotational spring at ends; empty field = use built-in default |
| Ni, Nj | kN/mm | Axial spring at ends (optional); empty field = rigid. Must be positive |

The axial springs act in series with the member, so its axial stiffness becomes
`1 / (L/EA + 1/Ni + 1/Nj)`. Use them for joint hardware with a given axial stiffness,
for example the 0.01 kN/mm that ASTIM assigns to column hardware, which leaves the
columns almost free axially.

If no `EJNT` line exists for an element, default joint stiffness is assigned in the model builder.

---

### `DMAT` — diaphragm material

```
DMAT, ID, NAME, Ex, Ey, Gxy, Nuxy, Gamma, Alpha
```

Plane-stress material used by diaphragm membrane elements. This remains the
low-level input for verification and advanced use when `Ex`, `Ey`, `Gxy`,
`Nuxy`, and membrane thickness should be specified directly.

| Field | Unit | Description |
|-------|------|-------------|
| Ex, Ey, Gxy | N/mm² | Orthotropic in-plane elastic constants |
| Nuxy | — | Major Poisson ratio |
| Gamma | kN/m³ | Weight density, stored for future use |
| Alpha | — | Thermal expansion coefficient, stored for future use |

For isotropic behavior, use `Ex = Ey = E`, `Gxy = E / (2(1 + nu))`, `Nuxy = nu`.

---

### `DIAP` — diaphragm region

```
DIAP, ID, NAME, TYPE, SRC, MAG/ID, T, THETA, RA, HMAX
```

| Col | Unit | Description |
|-----|------|-------------|
| TYPE | — | `0` = rigid, `1` = semi-rigid, `2` = flexible |
| SRC | — | `0` = explicit `DMAT`, `1` = timber floor, `2` = timber roof |
| MAG/ID | — | `SRC=0`: `DMAT` ID; `SRC=1/2`: floor/roof multiplier |
| T | mm | Membrane thickness (`SRC=1/2` defaults internally to 1000 mm if blank) |
| THETA | deg | Material axis angle in the membrane plane |
| RA | rad | Reference drift for timber conversion (default `1/150`) |
| HMAX | mm | **Metadata only** — maximum mesh/constraint spacing hint; not used by the current solver |

`TYPE=0` creates in-plane rigid-floor MPC constraints for nodes in the `DREG`
polygon (or an auto-derived polygon from `DMEM` when `DREG` is omitted).
`TYPE=1` uses `DMEM` membrane elements. `TYPE=2` stores metadata only.

Timber multipliers are converted internally to equivalent in-plane shear stiffness:

```
G*t = multiplier * 1.96 kN/m / reference_drift
```

Examples:

```
DIAP, 10, 2F_MAIN, 1, 1, 2.0, 1000, 0, 0.006667, 1820
DIAP, 20, ROOF_A, 1, 2, 1.0, 1000, 30, 0.006667, 1820
DIAP,  1, RC_SLAB, 1, 0, 10, 150, 0, ,
DIAP, 30, RIGID2F, 0, 0, , , 0, ,
```

---

### `DMEM` — 3-node CST membrane element

```
DMEM, ID, DIAP_ID, NODE1, NODE2, NODE3
```

Adds a 3-node constant-strain membrane element to a diaphragm. The element uses
local in-plane `u, v` displacement components and contributes stiffness to the
global translational DOFs `ux, uy, uz` of the three referenced nodes. Rotational
DOFs are not used by this element.

---

### `DCON` — diaphragm-to-member connection

```
DCON, DIAP, TRGT, ID, CONN, TOL, SPACING
```

| Col | Unit | Description |
|-----|------|-------------|
| TRGT | — | `0` = auto, `1` = element, `2` = node |
| ID | — | Element or node ID (`TRGT=0` → blank) |
| CONN | — | `0` = rigid in-plane tie, `1` = disconnected |
| TOL | m | Geometry tolerance for edge/triangle matching |
| SPACING | m | **Metadata only** — optional constraint spacing hint; not used by the current MPC generator |

`CONN=0` generates MPC constraints for horizontal `ux, uy` DOFs.

Examples:

```
DCON, 1, 0, , 0, 0.01
DCON, 1, 1, 201, 1,
DCON, 1, 2, 35, 0, 0.01
```

---

### `DREG` / `DOPN` — diaphragm outer polygon and openings

```
DREG, DIAP_ID, NODE1, NODE2, NODE3, ...
DOPN, DIAP_ID, NODE1, NODE2, NODE3, ...
```

**`DREG`** defines the outer polygon of a diaphragm region.

| Use | When `DREG` is needed |
|-----|------------------------|
| Rigid diaphragm (`TYPE=0`) | Required unless auto-derived from `DMEM` |
| Semi-rigid (`TYPE=1`) + `DLOD` area/mass | Recommended; auto-derived from `DMEM` outer boundary if omitted |
| Semi-rigid stiffness | Not used — stiffness comes from `DMEM` triangles |

When `DMEM` elements are supplied and `DREG` is omitted, the parser derives
the outer polygon by walking the exterior edges of the membrane mesh. An
informational warning is recorded in `mdl.input_warnings`.

When both explicit `DREG` and `DMEM` are supplied, the explicit polygon is used.
A warning is emitted if its node set differs from the `DMEM` outer boundary.

**`DOPN`** defines an opening polygon inside a diaphragm. Records are parsed
and stored, but **opening cut-outs are not applied** in the current analysis
engine. A warning is emitted when `DOPN` records are present.

---

### `CONS` — support (boundary condition)

```
CONS, NODE_ID, TX, TY, TZ, RX, RY, RZ
```

Each DOF: **`0` = free**, **`1` = fixed**.

---

## Shell elements (plates, walls, slabs)

Flat shell elements carry in-plane forces and plate bending at the same time.
They are meant for concrete slabs, walls and shells, steel plate structures and
CLT panels. The analysis is linear elastic. **This tool does not mesh**: the
elements are given in the input, normally written out from a Grasshopper mesh.

| Record | Content |
|--------|---------|
| `PSEC` | plate section: thickness and material |
| `PMAT` | orthotropic plate material (timber) |
| `PLAY` | layers of a laminated section (CLT) |
| `SHEL` | element: 3 or 4 nodes and a plate section |
| `SLOD` | surface load ([Loads](#loads)) |

A shell node has the same six degrees of freedom as a frame node, so members
and shells that share a node are connected without anything else.

### `PSEC` — plate section

```
PSEC, ID, NAME, MTYPE, MAT, T, THETA
```

| Field | Unit | Description |
|-------|------|-------------|
| MTYPE | — | `0` = isotropic, from a `MATE` record · `1` = orthotropic, from a `PMAT` record · `2` = layers given by `PLAY` records (leave MAT and T blank) |
| MAT | — | `MATE` id (MTYPE 0) or `PMAT` id (MTYPE 1) |
| T | mm | Thickness |
| THETA | deg | Angle of the section x axis from the projected global X axis, about the normal (see local axes under `SHEL`). Default 0 |

- **Isotropic (MTYPE 0)**: Poisson's ratio is taken as ν = E / 2G − 1 from the
  `MATE` record and must lie between 0 and 0.5. Steel (205000, 79000) gives
  0.30, concrete with G = E / 2.4 gives 0.20. A timber `MATE` record
  (E / G ≈ 15) is rejected: use `PMAT`.
- The weight per area is thickness × `Gamma` of the material. It is applied by
  `GLOD`, and so it also becomes mass in the eigenvalue and time-history
  analyses.

### `PMAT` — orthotropic plate material

```
PMAT, ID, NAME, EX, EY, GXY, NUXY, GXZ, GYZ, GAMMA
```

| Field | Unit | Description |
|-------|------|-------------|
| EX, EY | N/mm² | Young's modulus along the main axis (grain) and across it |
| GXY | N/mm² | In-plane shear modulus |
| NUXY | — | Poisson's ratio (strain in Y from stress in X); 0 is usual for timber boards |
| GXZ, GYZ | N/mm² | Transverse shear moduli. For a timber layer GYZ is the rolling shear modulus |
| GAMMA | kN/m³ | Unit weight (optional, default 0) |

`PMAT` ids are separate from `MATE` ids.

### `PLAY` — layer of a laminated plate section

```
PLAY, PSEC, NO, T, MTYPE, MAT, ANGLE
```

| Field | Unit | Description |
|-------|------|-------------|
| PSEC | — | Plate section (its MTYPE must be `2`) |
| NO | — | Layer number. `1` is the bottom layer (local −z side); the others follow upward |
| T | mm | Layer thickness |
| MTYPE, MAT | — | Material of the layer: `0` + `MATE` id, or `1` + `PMAT` id |
| ANGLE | deg | Main axis of the layer, measured from the section x axis. Default 0 |

The section stiffness is computed from the layers: membrane (A), bending (D),
their coupling (B, zero for a symmetric lay-up) and transverse shear (S). The
shear stiffness follows from the shear stress distribution of each direction
(equilibrium with the bending stresses), so a soft cross layer of CLT lowers it
as it should. A 5-layer CLT panel, 30 mm each, outer layers along the section x
axis:

```
PMAT,  1, CLT_L, 6000, 200, 400, 0.0, 400, 40, 4.0
PSEC,  2, CLT150, 2, , , 0.0
PLAY,  2, 1, 30.0, 1, 1,  0.0
PLAY,  2, 2, 30.0, 1, 1, 90.0
PLAY,  2, 3, 30.0, 1, 1,  0.0
PLAY,  2, 4, 30.0, 1, 1, 90.0
PLAY,  2, 5, 30.0, 1, 1,  0.0
```

### `SHEL` — shell element

```
SHEL, ID, PSEC, N1, N2, N3, N4
```

- Four nodes make a quadrilateral, three a triangle (leave N4 blank).
- The nodes go **around** the element. The normal (local z) follows the
  right-hand rule of that order; the **top** face is the +z side.
- `SHEL` ids are separate from `ELEM` ids.

Local axes, used for the results and for the material directions:

| Axis | Direction |
|------|-----------|
| z | Normal, from the node order |
| x | Global X projected on the element plane, then turned by `THETA` of the plate section about z. Where the normal is within 1° of global X (a wall in the YZ plane), global Y is projected instead |
| y | z × x |

So a floor slab has x = global X, and a wall in the XZ plane has x = global X
and y vertical. For a CLT wall with vertical outer layers, give `THETA = 90`.
The GUI shows the axes with **Results → Shell local axes**.

Element properties:

- Membrane: the quadrilateral has incompatible modes, so one element over the
  depth of a wall or deep beam is not too stiff in in-plane bending. The
  triangle has constant strain and **is too stiff in in-plane bending**; use
  quadrilaterals where that matters.
- Bending: thick-plate (Mindlin–Reissner) theory with MITC shear interpolation,
  usable for thin and thick plates.
- A curved surface is modelled with flat elements. The four nodes of a
  quadrilateral need not lie in one plane, but a strongly warped one is
  reported by a warning; split it into two triangles.
- Mesh size: results at the element centre converge at about the square of
  the element size. Eight or more elements across a span is a reasonable start.

Other analyses: in the eigenvalue, time-history and pushover analyses the shell
elements take part with their elastic stiffness and their mass, also when the
springs of the model are nonlinear. `stb solve` writes their stress resultants
and stresses; `stb dynamic` writes the envelope of their stress resultants
(`SMAX`, `SMIN`, and with static load cases `SSTA`, `SCMX`, `SCMN`); the
pushover analysis writes nothing for them.

---

## Loads

### `PLOD` — point load (nodal)

```
PLOD, NODE_ID, LC, PX, PY, PZ, MX, MY, MZ
```

Forces in **kN**, moments in **kNm**, in the **global** coordinate system.

Example (5 kN downward at node 1, load case 0):

```
PLOD, 1, 0, 0.00, 0.00, -5.00, 0.00, 0.00, 0.00
```

---

### `ELOD` — member distributed load (line load)

```
ELOD, ELEM_ID, LC, E_G, WXi, WYi, WZi, WXj, WYj, WZj[, T0, T1]
```

| Field | Description |
|-------|-------------|
| E_G | `0` = element local axes, `1` = global axes |
| WXi…WZj | Distributed load intensity at start/end (kN/m) |
| T0, T1 | Optional load range along the member (both or neither; empty = missing). `t = 0` at node Ni, `t = 1` at node Nj. Default `0, 1` (full length) |

With `T0`/`T1` the load is a linear segment: `Wi` acts at `T0`, `Wj` at `T1`,
linear in between, and zero outside `[T0, T1]`. It must satisfy
`0 <= T0 < T1 <= 1` (and `T1 - T0 > 1e-9`), otherwise the input is rejected.
A triangular or trapezoidal load is written as 2 or 3 `ELOD` records on the
same element and load case; segments are superposed. Records without
`T0`/`T1` behave exactly as before, and the `.out` input echo shows `T0, T1`
only for partial loads.

Example (10 kN/m downward, local axes, on the part of member 1 between 20 % and 40 % of its length):

```
ELOD, 1, 0, 0, 0.0, 0.0, -10.0, 0.0, 0.0, -10.0, 0.2, 0.4
```

---

### `EPLD` — member point load (concentrated load on a member)

```
EPLD, ELEM_ID, LC, E_G, PX, PY, PZ, T
```

| Field | Description |
|-------|-------------|
| E_G | `0` = element local axes, `1` = global axes |
| PX, PY, PZ | Concentrated force (kN) |
| T | Position along the member, `t = 0` at node Ni, `t = 1` at node Nj (required, `0 <= T <= 1`) |

The force acts at a point inside the member without adding a node. It is
handled like `ELOD` (fixed-end forces from the member shape functions,
including shear deformation), so displacements, reactions and member end
forces equal those of a member split at `T` with a `PLOD` at the new node.
The component along the member axis is applied as axial force.
Section-force diagrams show the jump in shear at `T`.

Example (20 kN downward, global axes, at 30 % of member 1):

```
EPLD, 1, 0, 1, 0.0, 0.0, -20.0, 0.3
```

---

### `ALOD` — area load (surface pressure)

```
ALOD, LC, PX, PY, PZ, ELEM1, ELEM2, ELEM3, ELEM4
```

| Field | Unit | Description |
|-------|------|-------------|
| PX, PY, PZ | kN/m² | Pressure components (global axes) |
| ELEM1…ELEM4 | — | Member IDs bounding the loaded panel (triangle: use 3 IDs; 4th optional) |

The pressure is distributed to the bounding members with the **tributary-area
method**: the panel surface is partitioned by nearest boundary edge
(medial-axis / 45° rule), and each member receives an equivalent
linearly-varying line load that reproduces the exact tributary resultant and
its centroid. This preserves global equilibrium and support reactions exactly,
including the member-axial pressure component. The bounding members must form a
single closed triangular or quadrilateral loop.

---

### `SLOD` — surface load on shell elements

```
SLOD, LC, TRGT, ID, DIR, P
```

| Field | Unit | Description |
|-------|------|-------------|
| TRGT | — | `0` = one element (`SHEL` id) · `1` = all elements of a plate section (`PSEC` id) · `2` = all shell elements (leave ID blank) |
| DIR | — | `0` = along the local z axis (normal) · `1`, `2`, `3` = global X, Y, Z per unit area of the surface · `4`, `5`, `6` = global X, Y, Z per unit area projected on the plane normal to the load |
| P | kN/m² | Load intensity; the sign follows the axis |

Examples: a floor live load of 2.0 kN/m² is `DIR 3, P -2.0`. Snow on a sloping
roof, given per horizontal area, is `DIR 6`. Pressure on a tank wall is
`DIR 0` (positive toward the +z side).

The load is turned into nodal forces with the element shape functions. The self
weight of the shells is not an `SLOD`: it comes from `GLOD`.

---

### `DLOD` — diaphragm load / seismic mass

```
DLOD, DIAP, LC, TYPE, ...
```

| TYPE | Following columns | Unit |
|------|-------------------|------|
| `0` AREA | PX, PY | kN/m² |
| `1` LINE | N1, N2, PX, PY | kN/m |
| `2` MBTR | ELEM, PX, PY | kN/m |
| `3` MASS | MASS, AX, AY | kg/m² |
| `4` WGHT | WGHT, AX, AY | kN/m² |

Examples:

```
DLOD, 10, 1, 0, 0.407, 0.0
DLOD,  1, 1, 1, 0, 1, 2.0, 0.0
DLOD,  1, 1, 4, 3.0, 1.0, 0.0
```

---

### `WWLL` — wood rated wall (multiplier input)

```
WWLL, ID, NAME, MODEL, M, L, H, DIR, RA, N1, N2, N3, N4, DIAP, LAYO[, MAT, T]
```

| Col | Unit | Description |
|-----|------|-------------|
| MODEL | — | `0` = equivalent brace, `1` = shear panel, `2` = membrane (reserved), `3` = wall element |
| M | — | Wall multiplier |
| L, H | m | Wall length and height for conversion (optional; derived from N1..N4 when blank) |
| DIR | — | `0` = X, `1` = Y |
| RA | rad | Reference drift angle (default `1/120`) |
| N1..N4 | — | Corner node IDs (bottom line, then top line) |
| DIAP | — | Diaphragm ID for in-plane MPC tie to the wall line (blank = none) |
| LAYO | — | Brace layout: `0` = single brace, `1` = X-brace pair (default) |
| MAT | — | Panel material (`MATE` id); required for `MODEL=3` |
| T | mm | Total panel thickness (both faces added for a wall panelled on both sides); required for `MODEL=3` |

The parser converts wall multiplier to allowable shear and stiffness:

```
Qa = 1.96 * m * L        (kN)
Delta = RA * H           (m)
K = Qa / Delta           (kN/m -> internally N/m)
```

For `MODEL=0`, diagonal length `d = sqrt(L^2 + H^2)` and
equivalent brace axial rigidity is:

```
EA = K * d^3 / L^2
```

For an X-brace pair, each brace uses half of this `EA`.

For `MODEL=1`, the panel is a spring of stiffness `K` on the shear deformation

```
delta = (avg top - avg bottom along a) + (H/L) * (right top - left top along b)
```

where `a` runs along the bottom edge and `b` lies in the panel plane perpendicular to it
(vertical for a wall). The panel acts along its own edge, and each column at the wall ends carries the full
overturning force `Q*H/L` over its height. Every corner node needs a member or a vertical support. `DIR` is
kept for reporting; a warning is issued when it differs from the wall line.

For `MODEL=3`, the wall is replaced by a wall element as in ASTIM (manual 2.3.5, method a).
A wall column runs between the mid points of the bottom and top edges. Rigid arms join it
to the corner nodes; they are rigid at the wall column and pinned at the corners. The wall
column uses the panel material `MAT` with

```
A  = t L
I  = alpha * t L^3 / 12
As = alpha * t L          (kappa = 1)
alpha = K (H^3 / (12 E I0) + H / (G As0)),   I0 = t L^3 / 12,  As0 = t L
```

so bending (fixed-fixed) plus shear deformation of the wall column gives the rated stiffness
`K`. Out of plane the wall column is given 1/1000 of `I`. Unlike `MODEL=1`, the wall carries
axial force and bending: vertical load and the overturning moment are shared between the wall
and the end columns according to their stiffness. The generated nodes, members and
material are not written back to the input file. The wall shear used in the checks is the
in-plane shear of the wall column.

Users input rated-wall properties (`M, DIR, RA`) and corner nodes (`N1..N4`).
`L` and `H` may be omitted; they are then computed from the node rectangle
(bottom/top corners are identified by Z). When `L` or `H` is provided explicitly,
that value is used and a warning is emitted if it differs from the node geometry
by more than 1 mm. Explicit brace/EA input is not required.

---

### `GLOD` — gravity / acceleration

```
GLOD, LC, GX, GY, GZ
```

Acceleration components in **m/s²** (e.g. `0, 0, -9.80665` for downward Z).

Applies to the frame members (section area × `Gamma`) and to the shell elements
(thickness × `Gamma`).

---

## Mass (eigenvalue analysis)

### `NMAS` — mass added at a node

```
NMAS, NODE_ID, MASS
```

Mass in **t** (1 t = 1000 kg), zero or positive. It is used only by the
eigenvalue analysis (`stb modal`, **Modal…** in the GUI), where it acts on the
node's translations. It is **not a load**: `stb solve` ignores it, so add a
`PLOD` or other load as well if the same item should also weigh on the
structure. Several `NMAS` lines for one node add up.

Example (2 t at node 1):

```
NMAS, 1, 2.0
```

The rest of the mass comes from the loads; see
[Eigenvalue analysis](#eigenvalue-analysis-stb-modal).

---

## Time-history analysis (optional)

These records hold the settings of `stb dynamic`; the static and eigenvalue
analyses ignore them. See [Time-history analysis](#time-history-analysis-stb-dynamic).

### `WAVE` — ground motion

```
WAVE, DIR, FILE[, SCALE]
```

| Field | Description |
|-------|-------------|
| DIR | `0` = X, `1` = Y, `2` = Z (`X`, `Y`, `Z` are accepted too). One record per direction |
| FILE | Ground acceleration file (`.acc`), relative to the folder of the `.dat` file |
| SCALE | Factor on the accelerations (default `1.0`) |

The ground motion is kept out of the `.dat` file. An `.acc` file is plain text:

```
# comment
NAME = El Centro 1940 NS
DT   = 0.02
UNIT = gal
0.0  1.2  -3.4  5.6 ...
```

| Key | Description |
|-----|-------------|
| `NAME` | Name shown in the results (default: the file name) |
| `DT` | Sampling interval in s. Without it, every data line is `time, acceleration` |
| `UNIT` | `gal` (= cm/s², default), `m/s2` or `g` |

Values may be separated by blanks, commas or line breaks, any number per line.
The record is taken as linear between samples and zero after its end.

### `DAMP` — damping

```
DAMP, TYPE, H1[, H2, MODE1, MODE2, T1, T2]
```

| TYPE | Damping matrix | Fields |
|------|----------------|--------|
| `0` | none | — |
| `1` | stiffness proportional, C = a·K | damping ratio `H1` at mode `MODE1` (default 1) |
| `2` | Rayleigh, C = a·M + b·K | `H1` at `MODE1` (default 1), `H2` at `MODE2` (default 2); `H2` blank = `H1` |

`T1`, `T2` (s) give the reference periods directly and replace `MODE1`,
`MODE2`. The two references of TYPE 2 must have different periods; in a
building the first two modes are usually the two horizontal directions, with
almost the same period, so name a higher mode (for example `DAMP, 2, 0.03,
0.03, 1, 4`). Without a `DAMP` record the analysis is undamped, with a warning.

### `DYNA` — time step and duration

```
DYNA, DT, TEND[, SNAP[, PDELTA[, KDAMP]]]
```

| Field | Unit | Description |
|-------|------|-------------|
| DT | s | Integration time step. Blank = the sampling interval of the ground motion |
| TEND | s | Duration. Blank = the length of the longest ground motion |
| SNAP | s | Interval at which whole deformed shapes are kept (default `0.02`) |
| PDELTA | — | `1` = include the P-Δ effect of the static load cases (`DSTA`). Nonlinear analysis only; default `0` |
| KDAMP | — | Stiffness-proportional damping follows `0` = the initial stiffness (default), `1` = the tangent stiffness. Nonlinear analysis only |

### `DLVL` — levels for the level response

```
DLVL, Z[, Z, ...]
```

Floor elevations in m. The nodes from a level up to the next one belong to
it, and `stb dynamic` reports per level the shear of the storey below (the
sum of the inertia forces at and above the level), the mass-weighted mean
displacement, and the drift angle of the storey below. The first storey is
measured from the lowest support. Without `DLVL`, the tops of the storeys of
the project file next to the model are used when there is one (Full edition);
otherwise no level response is written.

### `DOUT` — history output

```
DOUT, TYPE, ID[, ID, ...]
```

`TYPE` `0` = nodes, `1` = elements, `2` = rated walls (`WWLL` ids). Time
histories are written for these ids. Maximum values are written for every
node, element and wall regardless. Without any `DOUT` record the history of
the highest node is written.

### `DSTA` — static load cases to combine

```
DSTA, LC[, FACTOR]
```

One record per load case; `FACTOR` defaults to `1.0`.

In a nonlinear analysis (the model has `NLEJ`, `NLAX` or `NLWW` records)
these load cases are put on the structure before the ground motion starts:
they use up part of the strength of the springs and give the axial forces of
the P-Δ effect. In a linear analysis they do not change the response: the
static member
forces and wall shears of these load cases, each times its factor, are
written next to the envelopes of the time-history analysis and added to them
(`ESTA`, `ECMX`, `ECMN`, `WCMB`). Typically the long-term cases, e.g. dead
load and seismic live load. The response itself (displacements, base shear,
`EMAX`/`EMIN`, histories) stays that of the ground motion alone. The model is
solved statically for this, so these load cases must solve.

---

## Nonlinear springs and pushover analysis (optional)

These records are read by `stb pushover` (static elasto-plastic analysis by
load increments) and by `stb dynamic` (time-history analysis, which becomes
nonlinear when the model has them). `stb solve` and `stb modal` ignore them:
the springs keep their elastic stiffness there.

Members stay elastic. Yielding is put into springs at three places: the
rotations at member ends (`NLEJ`), the axial stiffness of a member such as a
brace (`NLAX`), and the shear of a rated wall (`NLWW`). Each names a skeleton
curve (`SKEL`).

### `SKEL` — skeleton curve

```
SKEL, ID, NAME, HYST, SIDE, F1, A2[, F2, A3[, F3, A4 ...]]
```

| Col | Unit | Description |
|-----|------|-------------|
| ID | — | Skeleton id, `1` or more |
| HYST | — | Hysteresis rule for unloading and reloading, see below: `0` = origin-oriented slide, `1` = slip (timber), `2` = bilinear / multilinear kinematic (steel), `3` = Takeda type (reinforced concrete). `stb pushover` only goes up the skeleton, so the rule matters for `stb dynamic` |
| SIDE | — | `0` = both signs (symmetric), `1` = positive side only, `-1` = negative side only. With `1` an axial spring works in tension only and is slack in compression |
| F1, F2, ... | kN or kNm | Force at the break points: kNm for `NLEJ`, kN for `NLAX` and `NLWW`. `F1` is the yield force |
| A2, A3, ... | — | Stiffness after each break point divided by the initial stiffness |

The spring keeps the stiffness the model gives it up to `F1`. Beyond `F1` its
stiffness is `A2` times the initial one up to `F2`, then `A3` times, and so
on; the last ratio holds from there on. `0` as the last ratio is a plateau
(perfectly plastic). A negative ratio is a falling branch: the next force
must then be lower, and a falling last branch stops at zero force.

Hysteresis rules (`HYST`). All of them follow the skeleton while the
deformation grows beyond what was reached before.

| HYST | Rule | Unloading and reloading |
|------|------|-------------------------|
| `0` | Elastic unloading | Unloads at the initial stiffness down to zero force, slides at zero force, and picks the skeleton up again where the other side was left. Tension-only braces (`SIDE 1`) |
| `1` | Slip | Each side keeps its largest point. Below it the force is on the line of the initial stiffness through that point, and zero where that line is below zero: the slack of a nailed or bolted timber wall or joint. A cycle inside the largest deformation absorbs no energy |
| `2` | Bilinear (kinematic) | Unloads at the initial stiffness and yields again after twice the yield force (Masing rule; with several break points the loop is the skeleton at twice the scale). Needs `SIDE 0` and ratios that do not rise and are not negative |
| `3` | Takeda type | `F1` = cracking, `F2` = yield (with `F1` alone they coincide). Unloads at a stiffness that drops as the largest deformation grows: (Fm + Fc) / (dm + dc) before yielding, (Fy + Fc) / (dy + dc) × (dm / dy)^−0.4 after. From zero force it aims at the largest point of the other side (its cracking point at first, its yield point once either side has yielded). Needs `SIDE 0` |


```
SKEL, 1, MP100,  0, 0, 100.0, 0.0                    # hinge, Mp = 100 kNm, perfectly plastic
SKEL, 2, WALL,   0, 0, 4.0, 0.3, 6.0, -0.2, 2.0, 0.0 # yields at 4 kN, peak 6 kN, falls to 2 kN
SKEL, 3, BRACE,  0, 1, 50.0, 0.01                    # tension only, yields at 50 kN
```

For a member end that is rigid in the model (no `EJNT` spring), the hinge is
rigid until `F1`, and the ratios refer to 6EI/L of the member (EI about the
axis of the rotation, L the member length).

### `NLEJ` — nonlinear member-end rotation

```
NLEJ, ELEM, Ryi, Rzi, Ryj, Rzj
```

A `SKEL` id for each end rotation (the columns of `EJNT`); blank or `0`
leaves that rotation linear. The end may be rigid or carry an `EJNT` spring,
whose stiffness is then the initial stiffness of the hinge. A pinned end
(`EJNT` value `0`) cannot take a hinge.

### `NLAX` — nonlinear axial stiffness

```
NLAX, ELEM, SKEL
```

The axial force of the member follows the skeleton; EA/L is the initial
stiffness. Tension is positive, so `SIDE = 1` makes a tension-only brace.

### `NLWW` — nonlinear rated wall

```
NLWW, WALL, SKEL
```

The shear of the rated wall (`WWLL` id) follows the skeleton, in kN. The
wall's own stiffness is the initial stiffness. Supported for the shear panel
model (`MODEL = 1`) and for equivalent braces (`MODEL = 0`, where each brace
follows the wall's curve scaled to its share); not for the wall element
(`MODEL = 3`).

### `PSTA`, `PLAT` — load cases of the pushover analysis

```
PSTA, LC[, FACTOR]
PLAT, LC[, FACTOR]
```

`PSTA`: load cases put on first and held (long-term loads). `PLAT`: load
cases multiplied by the load factor λ (the lateral load pattern). One record
per load case; `FACTOR` defaults to `1.0`. At least one `PLAT` is needed.

### `PUSH` — pushover settings

```
PUSH, CTRL, TARGET, STEPS[, NODE, DIR, PDELTA]
```

| Col | Unit | Description |
|-----|------|-------------|
| CTRL | — | `0` = load control (λ is raised to `TARGET`), `1` = displacement control (the control node is moved to `TARGET`) |
| TARGET | — or mm | Largest load factor (default `1`), or the displacement of the control node in mm |
| STEPS | — | Number of increments (default `50`) |
| NODE | — | Control node (default: a node at the top) |
| DIR | — | Direction of the control displacement: `0`/`X`, `1`/`Y`, `2`/`Z` (default: the direction of the lateral loads) |
| PDELTA | — | `1` = include the P-Δ effect of the axial forces under the `PSTA` loads |

Load control cannot pass a peak of the load–displacement curve; use
displacement control to follow yielding to a mechanism or a falling branch.
The level table uses the elevations of `DLVL` (see above).

---

## Load cases and combinations (optional)

### `LNME` — load case type (optional metadata)

```
LNME, LC_ID, TYPE[, LABEL]
```

| TYPE | Meaning | LABEL |
|---:|---|---|
| 1 | DL (dead / fixed load) | optional |
| 2 | LL (live load) | optional |
| 3 | LL(E) (live load for seismic weight) | optional |
| 4 | S (snow) | optional |
| 5 | W (wind) | optional |
| 6 | E (earthquake / horizontal seismic) | optional (e.g. `EQX`, `EQY`) |
| 7 | custom | **required** |

Examples:

```
LNME, 0, 1
LNME, 1, 2
LNME, 2, 3
LNME, 3, 6, EQX
LNME, 4, 6, EQY
LNME, 5, 7, COMB1
```

Legacy text names (`DL`, `EQX`, etc.) in the TYPE column are still accepted and mapped to the codes above.

### `LCMB` — load combination

```
LCMB, COMB_LC, NAME, factor1, lc1, factor2, lc2, ...
```

Creates a combined load case `COMB_LC` from existing cases with factors.  
Pairs of `(factor, lc)` repeat for each term.

---

## Post-processing / plotting (optional, GUI)

### `AXIS` — plot axis definition

```
AXIS, ID, NAME, V_H, NODE_ID, X_DIR
```

| V_H | `0` = vertical plane, `1` = horizontal |
| X_DIR | For vertical: `0` = global X, `1` = global Y |

---

### `PLOT` — plot request

```
PLOT, ID, NAME, AXIS_ID, TYPE, LC, SCALE, DEFFAC
```

| TYPE | Meaning |
|------|---------|
| 0 | Model |
| 1 | Load |
| 2 | Force diagram |
| 3 | Utilization |

---

## Minimal input example

See `examples/cantilever.dat`:

```
MATE, ...
SECT, ...
NODE, ...
ELEM, ...
CONS, ...
PLOD, ...
```

Run:

```bash
.venv/bin/stb solve examples/cantilever.dat -o examples/cantilever.out -q
```

---

## Output format (after `stb solve`)

Result files are text, with records such as:

| Tag | Content |
|-----|---------|
| `SPRP` | Section properties (computed) |
| `NDSP` | Nodal displacements (m, rad) |
| `REAC` | Reactions at constrained nodes: Tx, Ty, Tz (kN), Rx, Ry, Rz (kNm) |
| `EFRC` | Element end forces (kN, kNm) |
| `EWLD` | Element load segments for section-force diagrams: `EWLD, LC, ELEM, T0, T1, WXi, WYi, WZi, WXj, WYj, WZj` (local axes, kN/m, WY/WZ in the diagram sign convention of `EFRC`); written only for members that carry line loads. A row with `T0 = T1` is an `EPLD` point load at `T0`, and its W values are the force in kN |

See `examples/cantilever.out` for a full example.

Shell elements add three groups (only when the model has `SHEL` records):

| Tag | Content |
|-----|---------|
| `SFRC` | `SFRC, LC, SHEL, NX, NY, NXY, MX, MY, MXY, QX, QY`: stress resultants at the element centre in the local axes. N and Q in kN/m, M in kNm/m. `MX` is the moment that bends the x direction (stresses σx); positive = tension on the top face (+z). `QX` is the transverse shear on the face normal to x |
| `SSTR` | `SSTR, LC, SHEL, FACE, SX, SY, TXY, S1, S2, VM, TXZ, TYZ` (N/mm²): stresses on the top face (`FACE 1`) and the bottom face (`-1`), principal stresses, von Mises stress, and the largest transverse shear stresses over the thickness |
| `SLYR` | `SLYR, LC, SHEL, LAYER, POS, S1, S2, T12, T13, T23` (N/mm²), for layered sections only: stresses of each layer in its material axes (1 = main axis) at the top (`POS 1`) and bottom (`-1`) of the layer, and the largest transverse shear stresses in the layer. `T23` of a timber layer is the rolling shear |

The values are those at the element centre. Peak values at a support or under
a point load need a finer mesh there.

Reading results from a script (`e.forces` sign convention, reactions, diaphragm shear) is described in
`docs/project_format.md`, "解析結果をスクリプトで使う".

---

## Eigenvalue analysis (`stb modal`)

```bash
.venv/bin/stb modal mymodel.dat -o mymodel.eig -n 6
```

Solves K φ = ω² M φ with the stiffness, diaphragm ties and supports of the
static analysis, and writes the natural periods, frequencies, participation
factors, effective mass ratios and mode shapes.

**Mass.** A lumped mass on the nodal translations (no rotational inertia),
the sum of:

1. **Load cases.** The downward nodal loads of the chosen load cases, divided
   by g = 9.80665 m/s². All load kinds count (`PLOD`, `ELOD`, `EPLD`, `ALOD`,
   `GLOD` self-weight); member loads go to the member's end nodes. By default
   these are the seismic-weight cases, chosen as the seismic load calculation
   chooses them: the `load_conditions.seismic.weight_load_cases` of the
   project file next to the model (`model.project.json`) if it names any,
   else `LNME` TYPE 1 (DL) and TYPE 3 (LL(E)). A warning is given when the
   self-weight (`GLOD`) load case is not among them, which happens when it has
   no `LNME` TYPE 1 label. Upward loads are taken as zero mass, with a warning.
2. **`NMAS` records.**

| Option | Effect |
|--------|--------|
| `-n`, `--modes N` | Number of modes (default 6) |
| `--mass-lc auto` | Mass from the seismic-weight load cases: the project file's, else `LNME` TYPE 1 and 3 (default) |
| `--mass-lc none` | `NMAS` masses only |
| `--mass-lc 1,3:0.5` | Named load cases, each with an optional factor |
| `--vertical` | Put the mass on Z too (default: X and Y only, for the horizontal periods of a building) |

**Output (`.eig`).**

| Tag | Content |
|-----|---------|
| `MODE` | Mode number, period T (s), frequency f (Hz), ω (rad/s), then per mass direction: participation factor β, effective mass ratio, cumulative effective mass ratio |
| `MASS` | Mass lumped at each node (t) |
| `MSHP` | Mode shape: `MSHP, MODE, NODE, DX, DY, DZ, RX, RY, RZ` |

Mode shapes are scaled so that the largest translation is +1, and β is given
for that scaling. The effective mass ratios are relative to the mass on the
free degrees of freedom (mass on supported DOF is left out), so they add up to
1 over all modes.

A model with no mass, with mass only on supports, or with a mechanism that
carries mass stops with an analysis error (exit code 2).

From Python: `modal_model(mdl, num_modes=6, mass_load_cases="auto", vertical=False)`
returns the result (also kept in `mdl.modal`): `periods`, `frequencies`,
`omegas`, `participation`, `effective_mass_ratio`, `shapes`, `node_mass_kg`.
`format_modal_results(mdl)` gives the `.eig` text.

---

## Time-history analysis (`stb dynamic`)

```bash
.venv/bin/stb dynamic mymodel.dat -o mymodel.dyn
.venv/bin/stb dynamic mymodel.dat --wave x=wave.acc --wave y=wave.acc:0.5 --damping 0.05 -o mymodel.dyn
```

Solves M ü + C u̇ + K u = −M r a_g(t) for the displacement u relative to the
ground, with the stiffness, diaphragm ties, supports and mass of the
eigenvalue analysis (see above for where the mass comes from). The model is
not reduced to a stick model: every node and member takes part. Without
nonlinear springs the response is linear elastic, and it is the response to
the ground motion alone. Static load cases can be added to the member forces
and wall shears afterwards (`DSTA` or `--static-lc`).

**Nonlinear analysis.** When the model has nonlinear springs (`SKEL` with
`NLEJ`, `NLAX`, `NLWW`), the same command solves M ü + C u̇ + F(u) =
P_static − M r a_g(t): the springs follow their skeleton and hysteresis rule,
with Newton iterations in every time step. The static load cases (`DSTA` or
`--static-lc`) are put on the structure first, and the displacements, member
forces (`EMAX`, `EMIN`, `THEL`) and wall shears written are the change from
that state; `ESTA` and `WCMB` give the forces of that state, `ECMX` / `ECMN`
the totals. A step that does not converge is halved (up to 8 times). The
members themselves stay elastic. `--linear` keeps the springs elastic.

Integration is Newmark's average acceleration method (β = 1/4), which is
stable for any time step; accuracy needs a step of about 1/20 of the shortest
period of interest or less, and a warning is given when the step is longer
than 1/20 of the first period.

| Option | Effect |
|--------|--------|
| `--wave x=FILE[:SCALE]` | Ground motion in X (`y=`, `z=` likewise; repeat the option). Replaces the `WAVE` records. Paths are relative to where the command runs |
| `--dt`, `--duration` | Time step and duration in s (replace `DYNA`) |
| `--damping H` | Stiffness-proportional damping with ratio H at the first mode (replaces `DAMP`) |
| `--mass-lc`, `--vertical` | As for `stb modal`. A Z ground motion puts mass on Z by itself |
| `--levels Z1,Z2,...` | Floor elevations for the level response (replaces `DLVL`) |
| `--static-lc LC[:FACTOR],...` | Static load cases added to the force envelopes, e.g. `0,1:0.5`. `mass` = the load cases that define the mass, `none` = none (replaces `DSTA`) |
| `--no-history` | Write the maximum values only |
| `--linear` | Keep the nonlinear springs elastic (linear analysis) |
| `--pdelta` | P-Δ effect of the static load cases (replaces `DYNA` PDELTA; nonlinear analysis) |
| `--tangent-damping` | Stiffness-proportional damping follows the tangent stiffness (replaces `DYNA` KDAMP; nonlinear analysis) |

Output (`.dyn`, `#` lines are comments):

| Record | Content |
|--------|---------|
| `MODE` | Natural periods and the damping ratio each mode gets |
| `BSMX` | Largest base shear per direction, its time, and the base shear coefficient |
| `LVMX` | Per level: largest storey shear, displacement and drift angle (when levels are given) |
| `NMAX` | Per node: largest displacement and velocity (relative to the ground) and absolute acceleration |
| `EMAX`, `EMIN` | Per element: envelope of the 12 member-end forces and the moments at mid-length (`Myc`, `Mzc`), signs as `EFRC`. Ground motion alone; each value is the largest (smallest) over time, not at one common time |
| `ESTA` | Per element: the static forces of the load cases to combine (only with `DSTA` / `--static-lc`) |
| `ECMX`, `ECMN` | Per element: `ESTA` + `EMAX` and `ESTA` + `EMIN` |
| `SMAX`, `SMIN` | Per shell element (`SHEL`): envelope of the 8 stress resultants at the element centre (`NX`, `NY`, `NXY` kN/m, `MX`, `MY`, `MXY` kNm/m, `QX`, `QY` kN/m), local axes and signs as `SFRC`. Ground motion alone (nonlinear analysis: change from the state under the static loads); each value is the largest (smallest) over time, not at one common time. The shell elements stay elastic |
| `SSTA` | Per shell element: the static resultants of the load cases to combine (only with `DSTA` / `--static-lc`) |
| `SCMX`, `SCMN` | Per shell element: `SSTA` + `SMAX` and `SSTA` + `SMIN` |
| `WMAX` | Per rated wall (`WWLL`): largest and smallest shear, and the shear angle \|Q\| / (K H). Ground motion alone |
| `WCMB` | Per rated wall: static shear, and static shear + largest and + smallest (only with `DSTA` / `--static-lc`) |
| `THBS` | History of ground acceleration and base shear |
| `THND` | History of the nodes named in `DOUT` |
| `THEL` | History of the member forces of the elements named in `DOUT` (ground motion alone) |
| `THWL` | History of the shear of the walls named in `DOUT` (ground motion alone) |
| `THEN` | History of input, kinetic, damping and strain energy (nonlinear: the last one is the work of the restoring forces, elastic energy plus the energy absorbed by the springs) |
| `SPMX` | Nonlinear analysis. Per spring: largest and smallest force and deformation (totals, with the static loads), ductility (largest deformation / yield deformation), cumulative inelastic deformation, deformation at the end, and the number of break points passed |
| `SYLD` | Nonlinear analysis. The order of yielding: the time at which each spring first passed each break point of its skeleton |
| `THSP` | Nonlinear analysis. Force – deformation history (the hysteresis loop) of the springs of the elements and walls named in `DOUT` |

The wall shear is positive when the top of the wall moves from its first to
its second bottom corner relative to the bottom. It is K × shear deformation
for a shear panel, the in-plane shear of the wall column for a wall element,
and the sum of the horizontal components of the brace forces for equivalent
braces.

The base shear is minus the sum of mass × absolute acceleration over the free
degrees of freedom. The header gives the energy balance error (largest
imbalance divided by the largest input energy); it stays at round-off level
for a healthy run.

From Python: `dynamic_model(mdl, waves={"x": "wave.acc"}, damping=0.05)`
returns the result (also kept in `mdl.dynamic`): `times`, `ground_acc`,
`base_shear`, `energy`, `max_disp`, `max_vel`, `max_acc`, `elem_max`,
`elem_min`, `node_hist`, `elem_hist`, `level_z`, `level_shear`, `level_disp`,
`level_drift()`, `snapshot_times`, `snapshot_disps` and
`modal` (the eigenvalue result of the same system). Arguments left out are
taken from the records. `format_dynamic_results(mdl)` gives the `.dyn` text.

A nonlinear result also has `nonlinear`, `springs`, `events` (step, spring,
break point), `spring_max_force`, `spring_min_force`, `spring_max_def`,
`spring_min_def`, `spring_ductility`, `spring_cum`, `spring_final_def`,
`spring_hist_def` / `spring_hist_force` (every step, every spring, unless the
model is very large), `residual_disp` and `cut_steps`. Arguments:
`nonlinear=False` keeps the springs elastic, `pdelta=True`,
`tangent_damping=True`.

Notes on the nonlinear analysis:

- With damping proportional to the initial stiffness, the damping forces of a
  yielding storey stay as large as if it were elastic, and the base shear
  (which is computed from the inertia forces and so includes the damping
  forces) can exceed the strength of the storey. `KDAMP 1` /
  `--tangent-damping` lowers the damping with the stiffness.
- Hinge strengths do not depend on the axial force, and springs at
  wall-element walls (`WWLL` MODEL 3) are not supported, as in `stb pushover`.
- `data/sample_pushover.dat` has the records for both analyses:
  `stb dynamic data/sample_pushover.dat -o out.dyn`.

`data/sample_wave.acc` is a synthetic record for trying the command out. It
is not a recorded earthquake and not a design ground motion.

---

## Pushover analysis (`stb pushover`)

```bash
.venv/bin/stb pushover mymodel.dat -o mymodel.psh
.venv/bin/stb pushover mymodel.dat --static-lc 0,3 --lateral-lc 1 --control disp --target 100 --steps 50 --pdelta -o mymodel.psh
```

Static elasto-plastic analysis by load increments: the initial load cases are
put on, then the lateral load cases are multiplied by a load factor λ that
grows step by step, with Newton iterations to equilibrium in every step. The
model is the one of the static solve (not reduced to a stick model) with the
nonlinear springs of `NLEJ`, `NLAX` and `NLWW`. Without any of them the
result is the elastic one, and a warning says so.

| Option | Effect |
|--------|--------|
| `--static-lc LC[:FACTOR],...` | Load cases put on first (replaces `PSTA`; `none` = none) |
| `--lateral-lc LC[:FACTOR],...` | Load cases multiplied by λ (replaces `PLAT`) |
| `--control load\|disp` | Load control or displacement control (default: `PUSH`, else load) |
| `--target` | Largest load factor, or the displacement in mm for `disp` |
| `--steps` | Number of increments (default 50) |
| `--node`, `--direction x\|y\|z` | Control node and direction |
| `--pdelta`, `--no-pdelta` | P-Δ effect of the axial forces under the initial loads |
| `--levels Z1,Z2,...` | Floor elevations for the level table (replaces `DLVL`) |
| `--step N` | Step whose displacements, member forces and springs are written (default: the last) |

Output (`.psh`, `#` lines are comments):

| Record | Content |
|--------|---------|
| `PSTP` | Per step: load factor, control displacement (mm), base shear of the lateral loads (kN), iterations, number of yielded springs. Step 0 is the state under the initial loads |
| `PYLD` | Yielding in order: the step in which a spring passed a break point of its skeleton (`POINT` 1 = yield) |
| `PSPR` | Per spring at the written step: force (kNm or kN), deformation (rad or mm), ductility, last break point passed |
| `PLVL` | Per level: storey shear of the lateral loads, displacement and drift angle measured from step 0 (when levels are given) |
| `PWLL` | Per rated wall: shear (kN) |
| `PNDS` | Nodal displacements at the written step (mm, rad), initial loads included |
| `PEFC` | Member forces at the written step, columns and signs as `EFRC`, initial loads included |

Springs are named by `KIND` (`EJNT`, `AXIAL`, `WALL`), the element or wall id
and the component (`Ryi`, `Rzi`, `Ryj`, `Rzj`, `N`, `Q`). The ductility is
force / yield force up to yield, and 1 + (deformation beyond yield) / (yield
force / reference stiffness) after it, with the largest deformation reached.

If a step cannot be brought to equilibrium even after halving it repeatedly,
the analysis ends there with a warning (`# WARNING: Stopped after step ...`)
and the steps reached are written. Under load control this is what happens
at the collapse load.

Under load control `TARGET` is a load factor, not a displacement: a value far
above the capacity (for example the 200 that was a displacement in mm) loads
the model many times over. When the springs keep some stiffness after
yielding the analysis does not stop, and the displacements become
meaningless. A warning is given when a displacement exceeds 1/10 of the
height of the model. To follow the response beyond the capacity, use
displacement control.

Things to know:

- **P-Δ** uses the axial force of each member under the initial loads, kept
  constant while the lateral loads grow, on the relative sideways displacement
  of the member's ends. This is the storey effect; the bowing of a single
  member between its ends needs intermediate nodes.
- **Perfectly plastic hinges on every member meeting at a joint** leave the
  rotation of that joint undetermined once all have yielded. Give the hinges a
  small positive ratio (e.g. `0.001`), or put the hinges on one side.
- The hinge of a rigid member end has a very large but finite stiffness
  (10⁶ × 6EI/L) before yield, so elastic results differ from `stb solve` in
  about the sixth digit.
- Loading is monotonic in practice; the hysteresis rule matters only where a
  spring unloads because forces are redistributed.

From Python: `pushover_model(mdl, lateral_load_cases={1: 1.0}, control="disp",
target=0.1, steps=50)` (target in m) returns the result (also kept in
`mdl.pushover`): `load_factor`, `control_disp`, `base_shear`, `disps`,
`elem_forces`, `springs`, `spring_force`, `spring_def`, `spring_ductility`,
`spring_segment`, `events`, `wall_shear`, `level_shear`, `level_disp`,
`level_drift()`, `stopped`. `format_pushover_results(mdl, step=None)` gives
the `.psh` text.

---

## Suggested order when writing a new file

1. `MATE`, `SECT`
2. `NODE`
3. `ELEM` (and optional `EJNT`)
   - optional shell elements: `PMAT`, `PSEC`, `PLAY`, then `SHEL`
4. `CONS`
5. `PLOD`, `ELOD`, `EPLD`, `ALOD`, `SLOD`, `GLOD` (and optional `LNME`, `LCMB`)
   - optional `NMAS` for the eigenvalue analysis
6. Optional `AXIS`, `PLOT` (mainly for GUI)

Validate before solving:

```bash
.venv/bin/stb validate mymodel.dat -v
```
