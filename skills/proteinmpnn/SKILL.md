---
name: proteinmpnn
description: >
  Inverse-fold a protein backbone (PDB structure) into amino-acid sequence with
  ProteinMPNN (Dauparas et al. 2022, github.com/dauparas/ProteinMPNN). Reach
  for this skill to run sequence design on RFdiffusion backbones, to redesign
  one chain of a PDB while holding interface residues fixed, or to generate a
  temperature-swept set of sequences for downstream folding.
license: Apache-2.0
category: biomodels
metadata:
  display-name: ProteinMPNN
  # github.com/dauparas/ProteinMPNN/blob/main/LICENSE: MIT (© 2022 Justas
  # Dauparas). verified 2026-06-30
  third_party:
    - kind: weights
      name: ProteinMPNN
      license: MIT
      terms_url: https://github.com/dauparas/ProteinMPNN/blob/main/LICENSE
---

# ProteinMPNN

ProteinMPNN is the default inverse-folding step in the binder pipeline: a
message-passing network that sees backbone geometry only, so it is the right
choice when the design surface is protein–protein and the wrong one as soon as
a ligand, nucleic acid, or metal is part of the interface — `ligandmpnn` adds
those atoms to the graph with a near-identical CLI, and `solublempnn` swaps in
weights trained on soluble structures for an expression-biased prior. Code and
weights are MIT (github.com/dauparas/ProteinMPNN). The model is small enough
to run on CPU — for a handful of sequences on one backbone that is seconds and
usually faster than dispatching a remote job; a GPU helps for batched
campaigns (hundreds of backbones or large `--num_seq_per_target`). Either way
the repo is cloned in-job — there is no PyPI dist and the checkpoints are
bundled in the repo.

## Running it

Locally, run this in a bash cell with no `working_dir`, so that the clone lands in
`repos/` in the session workspace; on macOS the sandbox may allow a new repository
only there. Do not clone into a folder the user shared: git folders there can be
read-only, and then `git clone` or `git checkout` fails. Later commands run inside
the clone, so input and output go through `$start`, the folder the cell started
in; give a file anywhere else by full path.

If this cell, or `solublempnn`'s, has already printed its `clone: <path>` line in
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
  --out_folder "$start/out_proteinmpnn" --num_seq_per_target 16 --sampling_temp "0.1"
```

Two flags trip almost everyone the first time. `--sampling_temp` is parsed as a
space-separated string so one run can sweep several temperatures; a single
value needs no quoting, but a multi-value sweep must be quoted
(`"0.1 0.2 0.3"`), and commas never split — `"0.1,0.2"` fails the float cast. `--pdb_path_chains` is also space-separated inside
one quoted argument (`"A B"`); a comma is kept as part of the chain ID.

Designs land in `out_proteinmpnn/seqs/<pdb_stem>.fa`. The first record is the input
sequence; each design header carries `score=` (mean negative log-likelihood —
lower is more confident), `global_score=`, and `seq_recovery=`. ProteinMPNN
writes sequences only — it does not thread them back onto the backbone; if you
need designed-sequence PDBs, the `ligandmpnn` runner writes them to
`backbones/` automatically and accepts `--model_type protein_mpnn` for the
same weights.

## A flat chain map in `--fixed_positions_jsonl` silently redesigns every residue

`--fixed_positions_jsonl` expects one JSON object per line keyed by the **PDB
stem** first, then chain, then a list of 1-indexed residue numbers:
`{"backbone": {"A": [10, 11, 12], "B": []}}`. Passing the inner
`{"A": [...]}` directly — the obvious guess — is silently treated as "no PDB
matched," and every position is redesigned. The bundled
`helper_scripts/make_fixed_positions_dict.py` writes the correct shape from a
chain and range string and is worth the extra call; the same outer-stem rule
applies to `--chain_id_jsonl` and `--tied_positions_jsonl`.

## Checkpoints — which one to pick

| `--model_name` | training noise | use |
|---|---|---|
| `v_48_002` | 0.02 Å | highest recovery; close-to-native redesigns |
| `v_48_020` (default) | 0.20 Å | de novo backbones — tolerates RFdiffusion imperfection |
| `v_48_030` | 0.30 Å | very rough backbones; lowest recovery |
| `--use_soluble_model` | — | swaps to the soluble-trained set; see `solublempnn` |

## Errors worth recognizing

| You see | It means / do this |
|---|---|
| `KeyError: 'A'` | Chain letter not in the PDB — `grep '^ATOM' file.pdb \| cut -c22 \| sort -u` to see what is. |
| `JSONDecodeError` on a `*_jsonl` flag | The flag wants a file path, not inline JSON; write the file first. |
| All positions redesigned despite `--fixed_positions_jsonl` | Outer PDB-stem key missing — see the gotcha above. |

---

**Next:** fold the designs in complex with the target via `boltz`, `chai1`, or
`esmfold2` and filter on ipTM.
