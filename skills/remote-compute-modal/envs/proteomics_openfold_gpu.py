"""OpenFold3 0.4.1 [cuequivariance].

[cuequivariance] extra requires torch>=2.7; openfold3 declares
rdkit + pdbeccdutils itself.

CLI: `run_openfold predict --query-json=<json> --output-dir=<dir>
     --inference-ckpt-path=/weights/checkpoints/of3-p2-155k.pt`

Query JSON shape (NOT AF3-style):
    {"queries": {"<name>": {"chains": [
        {"molecule_type": "protein", "chain_ids": ["A"],
         "sequence": "..."}]}}}

Gotcha: output mmCIF lacks _atom_site.occupancy — Bio.PDB.MMCIFParser
chokes; use gemmi or read B_iso_or_equiv (== per-atom pLDDT) directly.
"""

import modal

META = {
    "packages": ["openfold3", "torch"],
    "gpu_default": "A100-80GB",



    "egress_domains": ["api.colabfold.com"],
}

_ENV = {
    "OPENFOLD_CACHE": "/weights",



    "DS_BUILD_OPS": "0",
    "DS_SKIP_CUDA_CHECK": "1",
    "CUDA_HOME": "",
}
_CKPT_URL = (
    "https://openfold3-data.s3.amazonaws.com/openfold3-parameters/of3-p2-155k.pt"
)
_CKPT_SHA256 = "af09eac4f29cef856633af07558cb143226fe95ebbef2c20921769d4a5f4bee4"






_LEAVE_OUT_DISTRUSTED_CAS = (
    'PATH="$PATH:/opt/conda/bin"; '
    "b=/etc/ssl/certs/ca-certificates.crt; c=/etc/ca-certificates.conf; "
    "p='emsign|AAA Certificate Services'; "
    '{ if [ -f "$c" ]; then '
    "sed -i -E 's#^mozilla/(emSign_|Comodo_AAA_Services_root)#!&#' \"$c\" "
    "&& update-ca-certificates --fresh; "

    'else d=$(mktemp -d) && awk -v d="$d" '
    "'/-BEGIN CERTIFICATE-/ { n++ } { print > (d \"/\" sprintf(\"%04d\", n)) }' "
    '"$b" && for f in "$d"/*; do '
    'if openssl x509 -in "$f" -noout -subject 2>/dev/null | grep -iE "$p" >/dev/null; '
    'then rm "$f"; fi; done '
    '&& cat "$d"/* > "$b.new" && mv "$b.new" "$b" && rm -r "$d"; fi '
    '&& s=$(openssl crl2pkcs7 -nocrl -certfile "$b" '
    "| openssl pkcs7 -print_certs -noout | grep '^subject') "
    "&& n=$(printf '%s\\n' \"$s\" | grep -c .) && [ \"$n\" -ge 100 ] "
    "&& [ \"$(printf '%s\\n' \"$s\" | grep -ciE \"$p\")\" -eq 0 ] "


    "&& t=$(find -L /etc/ssl/certs -maxdepth 1 '(' -type f -o -type l ')' -exec sh -c '"
    'for f; do o=$(openssl crl2pkcs7 -nocrl -certfile "$f" </dev/null 2>/dev/null '
    '| openssl pkcs7 -print_certs -noout 2>/dev/null | grep "^subject"); '



    'if [ -n "$o" ] && [ "$(grep -aoE -e "-----BEGIN (X509 |TRUSTED )?CERTIFICATE" "$f" '
    '| grep -c .)" -eq "$(printf "%s\\n" "$o" | grep -c .)" ]; '
    'then printf "%s\\n" "$o"; else echo unreadable; fi; done'
    "' sh {} +) "
    "&& [ \"$(printf '%s\\n' \"$t\" | grep -c '^unreadable$')\" -eq 0 ] "
    "&& [ \"$(printf '%s\\n' \"$t\" | grep -c '^subject')\" -ge \"$n\" ] "
    "&& [ \"$(printf '%s\\n' \"$t\" | grep -ciE \"$p\")\" -eq 0 ] "
    '&& echo "Left the CA certificates that Claude Science never trusts out of this '
    "image's system certificate store; $n others remain in $b.\"; } "
    "|| { echo \"Stopped on purpose: this image's system certificate store still holds "
    "a certificate authority that Claude Science never trusts (emSign or AAA Certificate "
    "Services), or the store cannot be checked; the base image may have changed, so "
    'contact Anthropic support instead of removing this step." >&2; exit 1; }'
)


def build(
    *, secrets: dict[str, str] | None = None
) -> tuple["modal.Image", dict[str, "modal.Volume"], dict[str, str]]:
    secrets = secrets or {}
    img = (
        modal.Image.from_registry(
            "nvidia/cuda:12.4.1-runtime-ubuntu22.04", add_python="3.11"
        )
        .apt_install("aria2", "libxrender1", "libxext6", "libexpat1", "gcc")



        .run_commands(
            "printf '#!/bin/sh\\necho \"Cuda compilation tools, release 12.4\"\\n'"
            " > /usr/local/bin/nvcc && chmod +x /usr/local/bin/nvcc"
        )
        .pip_install("openfold3[cuequivariance]==0.4.1")



















        .run_commands(
            "python3 -c '"
            "import importlib.util, pathlib, sys; "
            'spec = importlib.util.find_spec("openfold3") '
            'or sys.exit("openfold3 is not importable after pip install"); '
            "p = pathlib.Path(spec.origin).parent / "
            '"projects/of3_all_atom/config/model_config.py"; '
            "src = p.read_text(); "
            'old = chr(34) + "use_deepspeed_evo_attention" + chr(34) '
            '+ ": not _is_rocm"; '
            'new = chr(34) + "use_deepspeed_evo_attention" + chr(34) '
            '+ ": False"; '
            'sys.exit(f"patch target not found in {p} - openfold3 '
            'model_config drifted") if old not in src else '
            "p.write_text(src.replace(old, new, 1)); "
            'print(f"patched {p}")'
            "'"
        )
        .env(_ENV)



        .pip_install("certifi==2026.10.18")
    )
    img = img.run_commands(_LEAVE_OUT_DISTRUSTED_CAS)
    vols = {
        "/weights": modal.Volume.from_name(
            "claude-science-openfold3-weights", create_if_missing=True
        ),
    }
    return img, vols, dict(_ENV)





HYDRATE = (
    "bash",
    "-lc",
    "set -e; mkdir -p /weights/checkpoints; cd /weights/checkpoints; "


    f'echo "{_CKPT_SHA256}  of3-p2-155k.pt" | sha256sum -c - 2>/dev/null || '
    "{ rm -f of3-p2-155k.pt; "
    f"  aria2c -x16 -s16 -o of3-p2-155k.pt {_CKPT_URL}; "
    f'  echo "{_CKPT_SHA256}  of3-p2-155k.pt" | sha256sum -c -; }}',
)
