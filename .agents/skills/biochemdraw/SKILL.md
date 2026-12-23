---
name: biochemdraw
description: Draw biochemical molecules (metabolites, nucleosides, cofactors, sugars, lipids) as SVG or PDF, compare related molecules on a shared core at identical coordinates, and draw reactions. Use for any structure figure request.
---

# biochemdraw

First look for the biochemdraw MCP tools (`resolve_molecule`, `draw`, `compare`, `reaction`). They are often not listed by name: search the deferred tool or Code Mode catalog for `biochemdraw`. If they exist, draw with them and follow [MCP tools](#mcp-tools). Only when that search finds nothing, run from the biochemdraw checkout (default `~/python/biochemdraw`) with `uv run biochemdraw <command> --json`. Read the JSON. Keys: `ok`, `outputs` (file paths, the preview PNG is the output name with `.png`), `molecules` (with `ids`, `source`, `smiles`, `charge_state`, `warnings`), and for `compare` the `core` SMARTS and `core_atoms` (one atom-index list per molecule, in query order).

## Steps

1. **Resolve.** `resolve "<name>"` for every molecule in the request. Done when each SMILES is the molecule the user means. NAD, NAD+ and NADH are different molecules, so check charge and hydrogens against the request.
2. **Pick the command** from the table.
3. **Draw with `--preview`.** The PNG lands beside the output.
4. **Look at the PNG.** Done when core position, labels, stereo wedges and crowding are all acceptable. Fix with the levers below and redraw. Report the figure only after you have looked at it.
5. **Report** output paths, the molecule IDs, and every warning from the JSON.

| Request | Command |
|---|---|
| one molecule | `draw <q> -o out.svg` (use `.pdf` for PDF) |
| unrelated molecules at one scale | `grid <q1> <q2> ... -o out.svg` |
| related molecules with a shared part | `compare <q1> <q2> ... -o out.svg` |
| separate files that line up | `compare ... --split dir/` |
| a Fischer projection of a sugar or alpha-amino acid | `draw <q> --projection fischer -o out.svg` (also `compare` and `grid`) |
| a Haworth projection of a ring sugar, nucleoside or glycoside | `draw <q> --projection haworth -o out.svg` (also `compare` and `grid`) |
| a nucleotide or glycoside with the sugar ring drawn the textbook way round | `draw <q> --orient-sugar -o out.svg` (also `compare` and `grid`) |
| a reaction | `reaction RHEA:<id>` or `reaction "A + B >> C + D"` |

## Input

- Prefer IDs: `CHEBI:<n>`, `CID:<n>`, KEGG `C00022`. Use `smiles:<SMILES>` for exact control, or a `.mol` path.
- An ambiguous name stops with a candidate list. Choose an ID, or pass `--first` to take the top ChEBI hit.
- Lookup order is ChEBI, PubChem, then OPSIN for systematic names (needs Java and `biochemdraw setup opsin` once). Each fallback adds a warning.
- "ChEBI was unavailable" means an outage, so retry later if the exact ChEBI species matters. A `CHEBI:` ID whose name states a charge, such as diphosphate(3−), is drawn as given.
- Labels show the text you typed.
- A name that falls back to PubChem is usually fine. Retry with a `CHEBI:` ID only if the SMILES looks wrong.

## Alignment

`--align` takes one of:

- `auto`: largest common substructure of all molecules. Use for a family that shares a scaffold.
- `ref` with `--ref <query>`: the common part between the reference and each molecule. Use when molecules differ widely and only pairs share a core.
- a SMARTS: you choose the core.
- a saved layout name or `.mol` path: core atoms and coordinates come from the file.

In one multi-panel file the core has identical coordinates inside each panel, not on the page. Use `--split dir/` when the user needs separate files that overlay exactly. Layout options are `--cols N` and `--labels name|id|none`.

The JSON reports the core (`core`, `core_atoms`). When the core is not the part the user cares about, pass a SMARTS. When fewer than 3 atoms are shared, split the set into groups.

`layout save <name> <query>` stores a molecule's coordinates. Edit the saved `.mol` by hand (`layout show <name> --json` gives the path) to fix a crowded drawing, then reuse it with `--align <name>`.

## Fischer projections

Use `--projection fischer` (Python: `projection="fischer"`) only when the user asks for a Fischer projection of a monosaccharide or an alpha-amino acid. It works with `draw`, `compare` and `grid`.

1. **Check the stereochemistry first.** `resolve` must give a SMILES with `@` at every stereocenter. A name without stereo (for example plain `glucose`) is drawn with arbitrary sides and a warning per center. Use a `D-` or `L-` name, a `CHEBI:` ID, or `smiles:`.
2. **Cyclic sugars** with a free anomeric OH are opened to the carbonyl form, with a warning. Tell the user the anomer is not shown.
3. **Unsupported molecules** stop with `ResolveError` (glycosides, nucleosides, oligosaccharides, branched sugars, inositol, peptides, proline, any other acyclic chain). Report the reason and offer the skeletal drawing instead. A ring form can use the Haworth projection below.
4. **Options.** `--rotate`, `--flip h` and `--highlight` are refused. `--abbrev`, `--cip` and, in `compare`, `--align` are ignored, and the JSON `notes` list says so. `--flip v` puts the other end of a sugar on top and is an error for amino acids. In `compare` and `grid` the panels share one scale and are top-aligned, so epimers line up row by row.
5. **Read the JSON.** `fischer[]` has `class`, `dl`, `top_group` and `ring_opened` per molecule. `dl` is read from the last stereocenter of a sugar or the alpha carbon of an amino acid, and is null when that center has no stereo (glycine). For an alditol with equivalent ends it depends on which end was put on top. Warnings are in `molecules[].warnings`: ring opening, unspecified stereo, and an arbitrary top end when both ends of the chain are equivalent.
6. **Look at the PNG.** Done when the top group is the expected one (CHO, CH2OH or COO-) and the sides match the known layout, for example D-glucose reads right, left, right, right from C2 to C5 and L-amino acids have the amine on the left.

## Sugar rings: Haworth and `--orient-sugar`

Use `--projection haworth` (Python: `projection="haworth"`) when the user asks for a Haworth projection. It needs exactly one pyranose or furanose ring and works for aldoses, ketoses, deoxy and amino sugars, glycosides, nucleosides, nucleotides and C-glycosides.

1. **Check the stereochemistry first.** Positions without `@` get the heavy substituent up, with a warning that names them. Use a name that carries stereo, a `CHEBI:` ID or `smiles:`.
2. **Unsupported molecules** stop with `ResolveError`: two or more sugar rings (sucrose, lactose, NAD+, dinucleotides), inositol, 1,6-anhydro sugars, rings of four or seven atoms. Report the reason and offer `--orient-sugar` on the skeletal drawing.
3. **Options.** `--rotate`, `--flip`, `--orient-sugar` and `--sugar-ring` are refused. `--highlight diff` marks the substituents that differ (anomers, epimers) and `--highlight core` the rest. `--cip` labels the ring carbons.
4. **Read the JSON.** `sugar[]` has `ring_size`, `anomeric`, `oriented` and `up_down` per molecule. `up_down` gives the side of the first heavy substituent at each ring carbon, numbered from the anomeric carbon (C2 in a 2-ketose). A bare vertical stub is a hydrogen and is never labeled. Check the picture against it, for example beta-D-glucopyranose is up, down, up, down, up from C1 to C5, and the alpha anomer has C1 down.
5. **Look at the PNG.** Done when the ring O is at the back, the anomeric carbon is at the right, the front edge is thick and no label sits on a bond.

Use `--orient-sugar` (Python: `orient_sugar=True`) to keep the skeletal drawing but turn the sugar ring to the textbook orientation: ring O on top for a furanose, upper right for a pyranose, anomeric carbon at the right, numbering clockwise. It is off by default. With several sugar rings it picks the nucleoside sugar, then the reducing end, then the ring with the most substituents; `--sugar-ring SMARTS` overrides this with the ring that holds the first matched atom. In `compare` the reference molecule is oriented and the others follow. Read `sugar[]` in the JSON: `oriented` is false and a note appears when the ring could not be placed, when a saved layout fixed the coordinates, or when `--rotate` or `--flip` moved it. `--orient-sugar` and `--sugar-ring` are skeletal only and are refused with Fischer and Haworth.

## Levers for the look

- `--highlight core|diff` colors the shared core or the differing atoms.
- `--abbrev auto` condenses SCoA, AMP and Ad. Name others explicitly (`--abbrev PPi,Pi`). Add your own to `~/.local/share/biochemdraw/abbreviations.toml`.
- `--rotate DEG` and `--flip h|v` apply to the whole set, so cores stay aligned.
- `--cip` adds R/S labels.
- `--style iupac|presentation` changes the scale and color. The default `acs1996` suits journal figures.
- `--neutral` keeps the uncharged form. The default is the estimated pH 7.3 form, and rule-based ionization warns whenever it changes a charge (neutral molecules such as nicotinamide have no warning), so pass `smiles:` with explicit charges when the exact species matters. The pH 7.3 default is right for physiological figures, and `--neutral` skips ionization. Report the warnings either way.
- `--text-as-text` writes real `<text>` for editing in Inkscape or Illustrator.
- Reactions: `--cofactors-on-arrow` moves ATP, NADH, H2O, PRPP, L-glutamine, L-glutamate and similar to text on the arrow (`--keep NAME` draws one anyway), `--enzyme "<name>"` labels the arrow, `--align-main` lines up the first substrate with the first product.
- Output extension picks the format: `.svg` or `.pdf`. Add `--opaque` for a white background.

## MCP tools

The steps, input forms, alignment and projection rules above apply. CLI flags are tool arguments with underscores (`--orient-sugar` is `orient_sugar`). The differences:

- `resolve_molecule` is step 1. `grid` is `compare` with `align=null`.
- Each drawing returns JSON (`outputs`, `molecules`, `warnings`) and the PNG preview, so step 4 is looking at the returned image.
- Pass `output` as an absolute `.svg` or `.pdf` path whenever the user keeps the file. Without it the figure lands in a temporary directory. Existing files, including the `.png` beside `output`, are overwritten.
- `opaque` defaults to true (the CLI defaults to transparent).
- `include_svg=true` returns the SVG text, for when you cannot read the server's files.
- Use the CLI for `--split`, `layout save` and `setup opsin`.

## From Python or a notebook

```python
import biochemdraw as bd

fig = bd.compare(["nicotinamide", "nicotinamide riboside", "NMN"], highlight="core")  # one list, not separate arguments
fig                       # as the last expression of a cell, it displays inline with its warnings
fig.save("out.pdf", preview=True)   # .svg or .pdf; preview=True also writes a PNG
```

- `bd.draw(query)` takes one string. `bd.compare(queries)`, `bd.grid(queries)` take a list. `bd.reaction(spec)` takes one string.
- Options are the CLI flags as keyword arguments (`highlight="core"`, `align="ref", ref="NAD+"`, `cofactors_on_arrow=True`, `keep=["NAD+"]`, `rotate=90`, `flip="h"`, `projection="fischer"` or `"haworth"`, `orient_sugar=True`).
- A `Figure` has `.save(path, preview=False)`, `.save_split(dir)`, `.svg`, `.molecules` (each with `ids`, `charge_state`), `.core`, `.core_atoms`, `.info` (for Fischer: `projection` and `fischer`; for Haworth and `orient_sugar`: `sugar`), `.notes` (ignored options) and `.warnings` (a list of strings, empty when none).
- Errors raise `bd.ResolveError` or `ValueError`.

To make a notebook, write the cells with `nbformat` and execute it so the figures are stored: `uv run jupyter nbconvert --to notebook --execute --inplace NAME.ipynb` (needs `uv sync --extra notebook`). Add a cell that prints `fig.warnings`. The repo has examples in `notebooks/`; `04_fischer.ipynb` and `05_haworth.ipynb` run offline. For a point-and-click form, offer `from biochemdraw.notebook import explorer; explorer()`.
