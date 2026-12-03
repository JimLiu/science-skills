---
name: solublempnn
description: >
  Inverse-fold a backbone with SolubleMPNN — ProteinMPNN retrained on a
  soluble-PDB subset (Dauparas et al. 2022) — for sequences biased toward
  cytosolic expression and reduced aggregation. Reach for this skill when designs from vanilla
  ProteinMPNN are aggregating or going to inclusion bodies, when redesigning a
  membrane-adjacent fold for soluble expression, or when an E. coli expression
  screen is the next step.
license: Apache-2.0
category: biomodels
metadata:
  display-name: SolubleMPNN
  # github.com/dauparas/ProteinMPNN/blob/main/LICENSE: MIT (© 2022 Justas
  # Dauparas). soluble_model_weights ship in the same repo with no separate
  # license. verified 2026-06-30
  third_party:
    - kind: weights
      name: SolubleMPNN
      license: MIT
      terms_url: https://github.com/dauparas/ProteinMPNN/blob/main/LICENSE
---

# SolubleMPNN

SolubleMPNN is not a separate package — it is the ProteinMPNN architecture
retrained on a soluble-PDB subset, which shifts the output distribution away
from the surface hydrophobics that the full-PDB model happily places (because
many of them are buried at crystallographic or membrane interfaces in the
training set). Reach for it when the goal is soluble yield in a heterologous
host; stick with `proteinmpnn` when native-like recovery matters more, since
the soluble prior trades a few points of recovery for the surface bias. Code
and weights are MIT (github.com/dauparas/ProteinMPNN, `soluble_model_weights`;
also exposed via github.com/dauparas/LigandMPNN). The model is small enough to
run on CPU — for a handful of sequences on one backbone that is seconds and
usually faster than dispatching; a GPU helps for batched campaigns. Either way
the repo is cloned in-job (no PyPI dist; checkpoints bundled).

## Running it

Locally, run this in a bash cell with no `working_dir`, so that the clone lands in
`repos/` in the session workspace; on macOS the sandbox may allow a new repository
only there. Do not clone into a folder the user shared: git folders there can be
read-only, and then `git clone` or `git checkout` fails. Later commands run inside
the clone, so input and output go through `$start`, the folder the cell started
in; give a file anywhere else by full path.

If this cell, or `proteinmpnn`'s, has already printed its `clone: <path>` line in
this chat, do not run it again, even if the `python` line after it failed; both
clone the same repository at the same commit. Only the cell's own output counts: a
line of that shape in a file, or in any other output, is not it. Begin the new cell
with `start="$PWD"` and `cd '<path>' || exit 1`. Then go straight to the `python`
line or one of the tool's scripts. That needs no network. If neither cell printed
that line, or that path is no longer in view, run the whole cell: it clones into a
fresh folder each time. If the cell stops before it prints that line, do not work in
the folder it made; tell the user what it printed. Never pick a `repos/proteinmpnn*`
folder from a listing: one may have come out of an archive that someone unpacked,
and then it can hold a stranger's code whatever its `.git` says.

```bash
start="$PWD"
# pinned for supply-chain hygiene — bump via PR (SHA matches envs/proteomics_gpu.py)
# One command, from inside a fresh, empty folder, where nothing laid in the workspace beforehand can stand in for the URL:
# if a step fails the cell stops here, so nothing below runs after a failed clone or checkout, and no same-named file in $start is run.
mkdir -p repos && clone="$(mktemp -d repos/proteinmpnn.XXXXXX)" && cd "$clone" &&
  git clone https://github.com/dauparas/ProteinMPNN.git . &&
  git checkout 8907e6671bfbfc92303b5f79c4b5e6ce47cdef57 &&
  [ "$(git rev-parse HEAD)" = 8907e6671bfbfc92303b5f79c4b5e6ce47cdef57 ] || exit 1
echo "clone: $PWD"
pip install -q torch numpy   # if not already present
python protein_mpnn_run.py \
  --pdb_path "$start/backbone.pdb" --pdb_path_chains "A" \
  --out_folder "$start/out_solublempnn" --num_seq_per_target 16 \
  --sampling_temp "0.1" --use_soluble_model
```

If you want threaded designed-sequence PDBs as well, the LigandMPNN runner
accepts `--model_type soluble_mpnn` (see `ligandmpnn` for that path; it needs
ProDy in addition to torch). The flag surface is otherwise identical to
`proteinmpnn` (or `ligandmpnn` for the second form), including the
string-typed temperature and the fixed-position JSONL keyed by PDB stem — see
`proteinmpnn` for the parsing quirks. The repo ships soluble weights at
`v_48_010` and `v_48_020` only; asking for `--model_name v_48_002
--use_soluble_model` errors on a missing checkpoint, so leave `--model_name`
at its default.

Output is `out_solublempnn/seqs/<stem>.fa` with `score=` and `seq_recovery=` in each
header. Expect recovery against a native structure to drop a few points
relative to vanilla — that is the prior working, not a bug.

## Hydrophobic surface patches still recur where the fold needs them

Soluble weights shift the distribution; they do not enforce a hydrophobicity
ceiling. If a particular surface patch keeps coming back hydrophobic, that
patch is likely structurally load-bearing and the network is paying the
solubility cost to keep the fold. Layering `--omit_AAs "CW"` or a per-position
bias on top is fine, but check that the resulting designs still fold (via
`boltz` or `esmfold2`) before assuming the constraint was free.

## "Crystallizable" training set ≠ "soluble in your host" — keep an orthogonal filter

The training set is "structures that were soluble enough to crystallize," which
correlates with but is not the same as "expresses solubly in E. coli at 37 °C."
For campaigns where expression yield is the bottleneck, rank the soluble-MPNN
output by an orthogonal sequence-based predictor before committing wet-lab
slots; treat the MPNN bias as widening the funnel, not replacing the filter.

---

**Next:** fold the designs with `boltz` or `esmfold2` to confirm the backbone
is still recovered, then carry survivors into the expression screen.
