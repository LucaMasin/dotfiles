---
name: biochemdraw
description: Draw biochemical molecules (metabolites, nucleosides, cofactors, sugars, lipids) as SVG or PDF, compare related molecules on a shared core at identical coordinates, and draw reactions. Use for any structure figure request.
---

# biochemdraw

Run from `~/python/biochemdraw` with `uv run biochemdraw <command> --json`. Read the JSON. Keys: `ok`, `outputs` (file paths, the preview PNG is the output name with `.png`), `molecules` (with `ids`, `source`, `smiles`, `charge_state`, `warnings`), and for `compare` the `core` SMARTS and `core_atoms` (one atom-index list per molecule, in query order).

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
| a reaction | `reaction RHEA:<id>` or `reaction "A + B >> C + D"` |

## Input

- Prefer IDs: `CHEBI:<n>`, `CID:<n>`, KEGG `C00022`. Use `smiles:<SMILES>` for exact control, or a `.mol` path.
- An ambiguous name stops with a candidate list. Choose an ID, or pass `--first` to take the top ChEBI hit.
- Lookup order is ChEBI, PubChem, then OPSIN for systematic names (needs Java and `biochemdraw setup opsin` once). Each fallback adds a warning.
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

## Levers for the look

- `--highlight core|diff` colors the shared core or the differing atoms.
- `--abbrev auto` condenses SCoA, AMP and Ad. Name others explicitly (`--abbrev PPi,Pi`). Add your own to `~/.local/share/biochemdraw/abbreviations.toml`.
- `--rotate DEG` and `--flip h|v` apply to the whole set, so cores stay aligned.
- `--cip` adds R/S labels.
- `--style iupac|presentation` changes the scale and color. The default `acs1996` suits journal figures.
- `--neutral` keeps the uncharged form. The default is the estimated pH 7.3 form, and rule-based ionization warns whenever it changes a charge (neutral molecules such as nicotinamide have no warning), so pass `smiles:` with explicit charges when the exact species matters. The pH 7.3 default is right for physiological figures, and `--neutral` skips ionization. Report the warnings either way.
- `--text-as-text` writes real `<text>` for editing in Inkscape or Illustrator.
- Reactions: `--cofactors-on-arrow` moves ATP, NADH, H2O and similar to text on the arrow, `--enzyme "<name>"` labels the arrow, `--align-main` lines up the first substrate with the first product.
- Output extension picks the format: `.svg` or `.pdf`. Add `--opaque` for a white background.

## From Python or a notebook

```python
import biochemdraw as bd

fig = bd.compare(["nicotinamide", "nicotinamide riboside", "NMN"], highlight="core")  # one list, not separate arguments
fig                       # as the last expression of a cell, it displays inline with its warnings
fig.save("out.pdf", preview=True)   # .svg or .pdf; preview=True also writes a PNG
```

- `bd.draw(query)` takes one string. `bd.compare(queries)`, `bd.grid(queries)` take a list. `bd.reaction(spec)` takes one string.
- Options are the CLI flags as keyword arguments (`highlight="core"`, `align="ref", ref="NAD+"`, `cofactors_on_arrow=True`, `keep=["NAD+"]`, `rotate=90`, `flip="h"`).
- A `Figure` has `.save(path, preview=False)`, `.save_split(dir)`, `.svg`, `.molecules` (each with `ids`, `charge_state`), `.core`, `.core_atoms` and `.warnings` (a list of strings, empty when none).
- Errors raise `bd.ResolveError` or `ValueError`.

To make a notebook, write the cells with `nbformat` and execute it so the figures are stored: `uv run jupyter nbconvert --to notebook --execute --inplace NAME.ipynb` (needs `uv sync --extra notebook`). Add a cell that prints `fig.warnings`. The repo has examples in `notebooks/`. For a point-and-click form, offer `from biochemdraw.notebook import explorer; explorer()`.
