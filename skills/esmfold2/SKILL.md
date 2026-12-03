---
name: esmfold2
description: >
  Biohub ESMFold2 / ESMFold2-Fast all-atom co-folding (Candido et al. 2026,
  github.com/Biohub/esm). Single-sequence and MSA modes; protein, DNA, RNA,
  ligand (CCD/SMILES), modified residues. FoldBench Ab-Ag 50-55%, PPI 70-77%
  DockQ-pass. MIT-licensed weights on HuggingFace org `biohub`. Use this skill
  when: (1) Predicting complex structures with single-sequence input, (2)
  Validating designed binders with ESMFold2-Fast, (3) Running ESMFold2 with MSA
  input, (4) Choosing kernel backend and sampling-step settings for
  paper-faithful throughput.

license: Apache-2.0
category: biomodels
requirements: [gpu]
metadata:
  display-name: ESMFold2
  # SKILL.md body: "**License:** MIT (code github.com/Biohub/esm + weights HF
  # `biohub/*`)"
  # github.com/Biohub/esm/blob/main/LICENSE.md: MIT (© 2026 Chan Zuckerberg
  # Biohub, Inc.). verified 2026-06-30
  third_party:
    - kind: weights
      name: ESMFold2 / ESMC
      provider: Biohub
      license: MIT
      terms_url: https://github.com/Biohub/esm/blob/main/LICENSE.md
---

# ESMFold2 (Biohub)

All-atom diffusion co-folding from the Biohub ESM release (2026). ESMFold2 =
48 pair layers with MSA support; ESMFold2-Fast = 24 layers, single-sequence
only, ~1.7x faster.

**License:** MIT (code github.com/Biohub/esm + weights HF `biohub/*`).
**Paper:** "Language Modeling Materializes a World Model of Protein Biology" (2026).

## Install

An A100/H100-class NVIDIA GPU with 40 GB or more of memory (short chains
already peak at 13 to 31 GiB) and **driver 580 or newer**; Python **3.12**, the
version this set-up has been built and run with. Biohub's `esm` package (3.4.0)
also accepts newer Python, and needs torch 2.11, whose Linux wheel is a CUDA 13.0
build. On the user's own GPU host run `nvidia-smi` BEFORE installing:
if "Driver Version" is below 580, stop and tell the user this set-up needs
NVIDIA driver 580 or newer, and give the two ways forward: a driver update by
whoever runs the machine, or their own Modal account with the bundled recipe
(below). On an older driver the install still succeeds, and loading the model
onto the GPU then fails with
`The NVIDIA driver on your system is too old (found version ...)`
(the number it prints is a CUDA version code, not the driver number
`nvidia-smi` shows).
Fresh venv; needs egress to PyPI and HF Hub (and to GitHub or
releases.astral.sh, if uv has to download Python 3.12):

```bash
pip install --no-cache-dir uv
uv venv --python 3.12 /work/venv && source /work/venv/bin/activate
uv pip install "torch==2.11.0"   # from PyPI this is the CUDA 13.0 build
uv pip install "esm==3.4.0" "transformers==4.57.6" "biotite==1.7.1" "hf-xet==1.7.0"   # Biohub's package from PyPI, with its dependencies
# Keep biotite and hf-xet at these versions, the ones this set-up was built and
# run with: esm accepts any biotite from 1.0.0 up and imports a private biotite
# function, and the weights download through an hf-xet function that 1.7.0
# marks deprecated.
# flash-attn is optional and untried with torch 2.11: skip it.
# Do NOT install transformer-engine — RuntimeError (not ImportError) on import
# slips the model module's guard and kills EsmFold2Model import.
```

**Pin the weights (required on the user's own GPU host; on Modal the
`esmfold2_gpu` env's hydrate step does the same).** Biohub changed the file
layout of the three repositories pinned below on 2026-09-16, and esm 3.4.0 is
known to load and fold only their June 2026 files. A `revision=` argument pins only
the repository named in the call; esm fetches ESMC-6B and `ccd.pkl` separately,
with no revision. So fetch the three snapshots once and point each `refs/main`
at its snapshot:

```bash
export HF_HOME="${HF_HOME:-/work/hf_cache}"
HF_HUB_OFFLINE=0 /work/venv/bin/python - <<'PY'
import os
os.environ.setdefault("HF_HOME", "/work/hf_cache")   # before huggingface_hub is imported
from huggingface_hub import snapshot_download
from huggingface_hub.constants import HF_HUB_CACHE
import pathlib
pins = {
  "biohub/ESMFold2":      "1ebf0e3481a5184eb6171d40615c79e384b48796",  # also holds ccd.pkl, which both variants need
  "biohub/ESMFold2-Fast": "b28d8ace5e05e61e5bec1e6820cfd3e221819d12",
  "biohub/ESMC-6B":       "45b0fa5d7fb06faefbd5e3b89bdcef35d564e79a",  # 25.4 GB; both variants load it
}
for repo, sha in pins.items():
  snapshot_download(repo, revision=sha)
  d = pathlib.Path(HF_HUB_CACHE, "models--" + repo.replace("/", "--"), "refs")
  d.mkdir(parents=True, exist_ok=True)
  (d / "main").write_text(sha)
PY
```

Every Python process that loads these models must set `HF_HUB_OFFLINE=1` (and
the same `HF_HOME`) before anything imports `huggingface_hub` (`esm` and
`transformers` both do), ESMC loads included, as the code below does. A shell
`export` does not reach later commands where each command runs in its own
shell, as on the remote-compute routes. ONE online load by name re-points
`refs/main` at the repository's latest commit and silently undoes the pin; if
that happens, run the block above again.

The bundled `esmfold2_gpu` Modal env (remote-compute-modal skill) is the
canonical, version-pinned recipe; it pins the same package and snapshots.

A Modal `esmfold2_gpu` image recorded in the `compute_details` ledger may be an
older build, and it is still the one a job gets: nothing rebuilds it by itself,
and asking for the env by name returns the ledger's latest block whatever its
`spec_sha`. In the first job you run on an `esmfold2_gpu` image from the ledger,
check before folding that `esm.__version__` is 3.4.0 and `certifi.__version__`
is 2026.10.18, the recipe's exact pins. If either differs, stop before folding
and rebuild, even if the job would run. Rebuild too if
`from esm.models.esmfold2 import …` raises `ImportError` or the job otherwise
fails before folding. To rebuild, run
`r = build_env('esmfold2_gpu', hydrate=True)` in a `compute_provider` cell and
pass `r['image']` as the job's image. Then replace the env's last `### env:`
block (the one a bare name resolves to) with the new one, using `compute_details`
with `mode: 'replace'` as remote-compute-modal's env-setup.md, "Recording the
result", describes, so that no later session picks up the old image.

On the user's own GPU host, if `from esm.models.esmfold2 import …` raises
`ImportError` under `/work/venv/bin/python`, or that interpreter reports an
`esm.__version__` other than 3.4.0, `/work/venv` holds a different
install: run the driver check and the `pip install` of uv above first, then move
the old one aside, `mv /work/venv "/work/venv.old-$(date +%s)"` (if it is a link
or can't be moved, ask the user), tell them where it is and how large (`du -sh`),
and go on above from `uv venv`, pin block included. If a step after the move
fails, move the failed one out of the way and the old one back to `/work/venv`.
Leave deleting it to them: it may hold more than this install.

**Gotchas:**
- **Default kernel backend is `None`** (reference PyTorch; ~12x slower than paper when measured on Biohub's former `transformers` fork). For speed call `model.set_kernel_backend('fused')` after `from_pretrained()`. See section below.
- On load, esm 3.4.0 warns that Transformer Engine is not installed (with a `pip install` hint) and hints to install flash-attn or xformers. It may also show a FutureWarning about legacy config paths. All are expected: install none of those packages (the install block above says why for transformer-engine).
- torch 2.11's Linux wheel is built for CUDA 13.0 and brings its own CUDA libraries; what must match is the host's NVIDIA driver (580 or newer; `nvidia-smi` shows it).
- Weights via Xet bridge ~300 MB/s: ESMFold2 1.36 GB, ESMFold2-Fast 0.76 GB, ESMC-6B 25.4 GB (both variants need it). The pin block caches them under `$HF_HOME` (default `/work/hf_cache`); use the same `HF_HOME` for every run.

## Usage — local model

```python
import os
os.environ.setdefault("HF_HOME", "/work/hf_cache")
os.environ["HF_HUB_OFFLINE"] = "1"   # before anything imports huggingface_hub: the pinned cache only
from esm.models.esmfold2 import (
    EsmFold2Model, ESMFold2InputBuilder, StructurePredictionInput,
    ProteinInput, DNAInput, RNAInput, LigandInput, Modification,
)

model = EsmFold2Model.from_pretrained("biohub/ESMFold2-Fast", device="cuda").eval()
# no alignment, as here; with alignments load "biohub/ESMFold2" (see "Which variant to use")
# for design: "biohub/ESMFold2-Experimental{,-Fast}{,-Cutoff2025}" (4 design-critic models,
#    loaded as EsmFold2ExperimentalModel; not in the pinned fetch above: add each to `pins`
#    first, with a 40-character commit SHA from before 2026-09-16; untried on esm 3.4.0)

spi = StructurePredictionInput(sequences=[
    ProteinInput(id="A", sequence=target_seq),
    ProteinInput(id="B", sequence=binder_seq),
    # DNAInput(id="C", sequence="ACGT", modifications=[Modification(position=1, ccd="C36")]),  # positions count from 0: 1 is the C
    # RNAInput(id="D", sequence="ACGU"),
    # LigandInput(id="L", ccd=["SAH"]),  # or smiles="..."
])
# Homodimer: ProteinInput(id=["A","B"], sequence=seq)

results = ESMFold2InputBuilder().fold(
    model, spi,
    num_loops=10,             # paper FoldBench eval: 10; 20-loop variant: 20
    # Of 68 passed in, esm 3.4.0 runs 46: see the note under "Paper-matched inference configuration".
    num_sampling_steps=68,    # paper eval: 68
    num_diffusion_samples=5,  # paper eval: 5/seed
    seed=0,
    # These three keep the call as it behaved on Biohub's former transformers fork;
    # fold()'s own defaults differ (see below). Windowed atom attention and the
    # filled-in MSA deletion features have no switch, so results still differ.
    lm_dropout=None,           # the checkpoint's own LM dropout, 0.25, on every loop (0 keeps it too)
    # MSA mode: keeps every row MSA.from_a3m(max_sequences=2048) reads (below);
    # None, or leaving it out, means 1,024. Complexes: see With-MSA mode.
    msa_max_depth=2048,
    msa_column_mask_rate=0.0,  # MSA mode: no column masking (None would mean the checkpoint's 0.1)
)
# fold() returns one result per diffusion sample: a list when
# num_diffusion_samples > 1, a single result (not a list) when it is 1.
if not isinstance(results, list):
    results = [results]
# Each carries .plddt [L] (0-1 scale; x100 for the usual 0-100), .ptm, .iptm,
# .pae [L,L], .pair_chains_iptm, .complex.to_mmcif().
# Rank complexes by ipTM and single chains by mean pLDDT, deciding by chain
# count: a single chain has no inter-chain pairs, so its ipTM means nothing, but
# esm 3.4.0 still returns a number for it, not None.
n_chains = len(results[0].complex.metadata.chain_lookup)   # one entry per chain
best_i = max(range(len(results)),
             key=lambda i: float(results[i].iptm) if n_chains > 1
                           else float(results[i].plddt.mean()))
# best_i says which sample was kept; results.index(best) raises on esm 3.4.0
# unless best is sample 0 (its == compares arrays).
best = results[best_i]
open("pred.cif", "w").write(best.complex.to_mmcif())
```

**Paper-faithful FoldBench settings:** 10 loops, 68 sampling steps, 25 seeds
x 5 diffusion samples; rank by ipTM (complexes) or pLDDT (monomers); ESMC
dropout 0.3 (`lm_dropout=0.3`), and in MSA mode `msa_max_depth=1024` with 10%
column masking (`msa_column_mask_rate=0.1`). Those three are esm 3.4.0's own
`fold()` defaults, so drop the three overrides above to use them.

## Model variants on HF `biohub/`

| repo | size | pair layers | MSA | use |
|---|---|---|---|---|
| `ESMFold2` | 0.94 GB + ccd.pkl 0.42 GB | 48 | yes | with alignments |
| `ESMFold2-Fast` | 0.76 GB | 24 | no | no alignment (start here) |
| `ESMFold2-Experimental{,-Fast}` | 0.90 / 0.72 GB | 48 / 24 | — | design search (Alg 11) |
| `ESMFold2-Experimental{,-Fast}-Cutoff2025` | 0.90 / 0.72 GB | — | — | design search + critic |
| `ESMFold2-Experimental-Fast-base{300M,600M,6B}-step{250k..1500k}` | — | — | — | 15 critic ensemble |

**Which variant to use.** With no alignment, start with ESMFold2-Fast, which
Biohub's model card calls "inference optimized". Use the full model, ESMFold2,
when you give it alignments (With-MSA mode below): the card says that mode is
for improved accuracy on difficult targets, and that ESMFold2-Fast is "not MSA
conditioned". No comparison of the two is on record for ligands, DNA or RNA
without an alignment, and the card's own two examples of that kind use one
each: either is a fair start, and the rule below applies.

**With no alignment, if `float(best.plddt.mean())` is below 0.70 (70 on the
0-100 scale), tell the user the confidence is low, fold once more with the other
of the two models, and show both results before relying on either.** When
scoring many designs, a low value is itself the result: do not refold. Free the
first model before loading the second (`import gc, torch`; then `del model`,
`gc.collect()`, `torch.cuda.empty_cache()`): each loaded model takes about
13 GiB of GPU memory, nearly all of it its own ESMC-6B.

## Throughput: `set_kernel_backend("fused")` for speed

(Unless a line says otherwise, the figures in this section were measured on the
kernels of Biohub's former `transformers` fork, June 2026, and have not been
re-measured on esm 3.4.0. On esm 3.4.0 `"fused"` has been run (2026-10-17: the
full model on ubiquitin and GFP, ESMFold2-Fast on GFP) with Triton's kernels
available and the fused backend selected; mean pLDDT stayed within a point
(0-100 scale) of the default backend's. Its speed on esm 3.4.0 has not been
compared with the default backend's on equal terms.)

**Default is the slow path.** `EsmFold2Model.from_pretrained(...)` loads with
`_kernel_backend=None` (reference PyTorch) and `chunk_size=64`. For speed call:

```python
import os
os.environ.setdefault("HF_HOME", "/work/hf_cache")
os.environ["HF_HUB_OFFLINE"] = "1"   # before anything imports huggingface_hub
from esm.models.esmfold2 import EsmFold2Model
# or "biohub/ESMFold2" when you give it alignments: see "Which variant to use"
model = EsmFold2Model.from_pretrained("biohub/ESMFold2-Fast", device="cuda").eval()
model.set_kernel_backend("fused")   # Triton TriMul/LN+SwiGLU/pair-bias kernels (esm/models/esmfold2/kernels/)
model.set_chunk_size(None)           # esm 3.4.0's own note: faster below ~600 residues, OOM-prone past that; keep the default 64 there
```

If `set_kernel_backend("fused")` or a fold under it raises, or a fold gives
non-finite coordinates, fall back to the default backend
(`set_kernel_backend(None)`). After a CUDA "illegal memory access" the process
cannot use the GPU again, so fall back in a new Python process.

`"fused"` gives ~1.5–6× trunk speedup over the reference backend, growing with
L; end-to-end `fold()` is diffusion-bound at short L so fused breaks even
around L≈300–400. Fused vs reference outputs are numerically consistent (pLDDT
within noise). `"fused"` (Triton comes with the GPU torch wheel) is meant for
**inference**: its kernels other than the pair-stack ones switch off under
backprop. Above ~L=1400
(`chunk_size=128`) it hits illegal memory access — fall back to
`set_kernel_backend(None)` + `set_chunk_size(64)`; validated through L=1024.
On esm's own copy of these kernels the same size limit has shown up as a
silently non-finite sample, not a crash (seen at 1,630 tokens with 5 samples on
esm 3.4.1.post1, a later release than this skill pins, and not re-run on 3.4.0;
the kernel's 32-bit offset puts the limit near 1,300 tokens for 5 samples): fold
one sample per call there, or check that every sample's coordinates are finite.

**Do NOT use** `set_kernel_backend("cuequivariance")`: it is not validated
here (the Modal recipe pins cuequivariance 0.11.1 with its compiled CUDA 13
ops; the earlier 0.10.0 wheel lacked them and **silently fell back** to the
reference path). **`apply_torch_compile()`** is an alternative (NOT additive — call
`set_kernel_backend(None)` first; esm 3.4.0 raises otherwise).

## ESMFold2-Experimental* — design hook

Experimental variants expose `res_type_soft` for gradient-guided design — see
`references/design-hook.md`. Do NOT use the fused backend with them (fp32/bf16
dtype crash, seen on Biohub's former `transformers` fork; the reference path is
correct).

## Gotcha: cusolver SVD poison + structseq constructor

The Kabsch alignment in `esm/models/esmfold2/layers.py` calls
`torch.linalg.svd(H32, driver="gesvd" if H32.is_cuda else None)` on batched 3x3
matrices. NaN/Inf inputs (degenerate diffusion samples) corrupt the cusolver
workspace — **all subsequent CUDA calls fail with "illegal memory access"**.
Monkeypatch: redirect small batched SVDs to CPU:

```python
_orig_svd = torch.linalg.svd
def _safe_svd(A, full_matrices=True, driver=None):
    if A.is_cuda and A.shape[-1] <= 4 and A.shape[-2] <= 4:
        Acpu = A.detach().float().cpu()
        if not torch.isfinite(Acpu).all():
            Acpu = torch.nan_to_num(Acpu, nan=0.0, posinf=1e6, neginf=-1e6)
        out = _orig_svd(Acpu, full_matrices=full_matrices)
        # torch.return_types.linalg_svd is a C structseq -> ctor takes ONE tuple.
        return type(out)(tuple(t.to(A.device, A.dtype) for t in out))
    return _orig_svd(A, full_matrices=full_matrices, driver=driver)
torch.linalg.svd = _safe_svd
```

Note `type(out)(tuple(...))`, **not** `type(out)(*(...))` — `torch.return_types.*` are
C structseqs whose constructor takes a single tuple argument.

## With-MSA mode

The full model, `biohub/ESMFold2`, is the one built to use alignments: load it
in place of ESMFold2-Fast, then pass per-chain MSA input via
`ProteinInput(id, sequence, msa=MSA)`.
The `MSA` object is `esm.utils.msa.MSA`:

```python
import os
os.environ.setdefault("HF_HOME", "/work/hf_cache")
os.environ["HF_HUB_OFFLINE"] = "1"   # before anything imports huggingface_hub
from esm.utils.msa import MSA
from esm.models.esmfold2 import (
    EsmFold2Model, ESMFold2InputBuilder, ProteinInput, StructurePredictionInput,
)

model = EsmFold2Model.from_pretrained("biohub/ESMFold2", device="cuda").eval()   # the full model
msa_A = MSA.from_a3m("/path/chain_A.a3m", max_sequences=2048)
msa_B = MSA.from_a3m("/path/chain_B.a3m", max_sequences=2048)
inp = StructurePredictionInput(sequences=[
    ProteinInput(id="A", sequence=seq_A, msa=msa_A),
    ProteinInput(id="B", sequence=seq_B, msa=msa_B),
])
# then fold `inp` with the Usage block's fold() call and ranking lines
```

**Gotchas:**
- Loading an alignment from an a3m file has not been tried on esm 3.4.0; the runs
  with alignments used made-up rows. `MSA.from_a3m` raises
  `ValueError: A3M match-column count mismatch` on any row
  whose match columns differ in number from the first row's, with or without
  `remove_insertions`. ColabFold a3m files often carry trailing **null bytes** and
  off-by-one rows vs the query — `tr -d '\000'` and force row 0 to the exact
  query sequence (or `MSA.from_sequences` on manually cleaned, query-length rows).
- **ESMFold2-Fast is not built to use alignments** (single-sequence only).
- `msa_max_depth` counts rows of the merged alignment. Rows with no `key=N` tag
  in their headers are laid side by side, so the merge is as deep as the deepest
  chain's alignment, and `msa_max_depth=2048` drops no rows when every chain was
  read with `max_sequences=2048` (run once on esm 3.4.0, with two chains of 2,048
  made-up rows each). Rows that share a `key=N` tag across chains are paired
  first and can make the merge deeper than any one chain's; then 2048 subsamples
  it (read from the code, not run).
- With-MSA mode improves AbAg interface pass-rate per the paper's evaluation.

## Paper-matched inference configuration

The paper's FoldBench protocol (section A.2.11):

| Parameter | Paper default | Paper "20lp" | Notes |
|---|---|---|---|
| `num_loops` (folding-trunk recycles) | **10** | 20 | +2pp on AbAg |
| `num_sampling_steps` (diffusion) | **68** | 68 | EDM-tuned; do **NOT** use 200; see the note below |
| seeds x diffusion samples | 25 x 5 | 25 x 5 | Fig S6/S7 oracle = best-of-125 |

Always pass `num_loops` and `num_sampling_steps`: esm 3.4.0's own `fold()`
defaults are 20 loops and 200 steps. On esm 3.4.0, passing 68 runs 46 steps: the
sampler builds a schedule of `num_sampling_steps` points and a final zero, drops
those above sigma 256 and starts at 256. Whether the paper's 68 counts steps
passed in or steps run is not known; keep 68.

## Training data cutoff

ESMFold2 and ESMFold2-Fast both use a **Sept 2021** PDB training cutoff (HF
`biohub/ESMFold2` README).

## ESMC language model

ESMC is the Biohub successor to ESM-2; three sizes: 300M (30L), 600M (36L),
6B (80L, d=2560). HF path on Biohub's former `transformers` fork: `AutoModelForMaskedLM.from_pretrained("biohub/ESMC-6B")`.

**Not re-validated on esm 3.4.0.** The ESMC examples here and in
`references/esmc.md` were written for Biohub's `transformers` fork, which is no
longer publicly available. Under this skill's install (`esm` 3.4.0,
`transformers` below 5) the `Auto*` loads of `biohub/ESMC-6B` fail (seen
2026-10-17: model type `esmc` is unknown there, and "Tokenizer class
ESMCTokenizer does not exist"). Do not pass `trust_remote_code=True` to any load
here: since 2026-09-16 the three model repositories (`biohub/ESMFold2`,
`ESMFold2-Fast`, `ESMC-6B`) carry their own Python files, which that flag would
run; the SAE repository was not looked at. Keep `esm` at 3.4.0 and
`transformers` below 5 in this environment, and set `HF_HUB_OFFLINE=1` (and
`HF_HOME`) in each process before any import, as the Usage block above does.
`references/esmc.md` names the classes esm 3.4.0 has instead; no ESMC example
has been run on esm 3.4.0. Biohub's current model cards describe the
re-laid-out weights and a newer stack; do not upgrade `esm` or `transformers`
to follow them.

On the former fork's HF tokenizer, **mask token is `<mask>`** (id 32) — use
`tok.mask_token`. The native-SDK `_` convention does NOT apply to it: `_` is
not in the vocab and encodes to `<unk>`, silently corrupting mutation scores.

Full API, mutation scoring, SAE features, contact prediction: see
`references/esmc.md`.
