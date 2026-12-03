"""Proteomics torch stack — Chai-1 + MMseqs2-GPU + ESM-2 + ProteinMPNN deps.

ProteinMPNN has no PyPI dist — the repo is baked into the image at
/app/proteinmpnn (pinned SHA; no job-time github.com egress needed); this
env provides its torch/numpy/biopython deps. torch 2.5.1 (PyPI
wheels bundle CUDA 12 + cuDNN). chai_lab 0.6.1 declares torch<2.7 so 2.5.1
satisfies it. ESM-2 loads via transformers.EsmModel (upstream fair-esm is
archived). nvidia/cuda runtime base is needed for the mmseqs prebuilt
binary's CUDA libs (debian_slim wouldn't have them on LD_LIBRARY_PATH).

Boltz-2 is in proteomics_boltz_gpu.py — its cuequivariance/CUDA-13/cublas
constraints fight everything else here.
"""

import modal

META = {
    "packages": ["chai_lab", "torch", "transformers", "Bio"],
    "gpu_default": "A100-80GB",
    "supersedes": ["chai_lab", "mmseqs2_gpu", "mpnn", "esm", "transformers_bio"],







    "egress_domains": [
        "api.colabfold.com",
        "huggingface.co",
        "*.hf.co",
        "chaiassets.com",
    ],
}

_ENV = {"CHAI_DOWNLOADS_DIR": "/weights/chai"}

_MMSEQS_SHA256 = "83969dd5c7d4c32858c2fc9a4d1024c15e8fe5da768ce76e787ab0195ffd64e7"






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
        .apt_install("wget", "git")
        .pip_install("torch==2.5.1")
        .pip_install(
            "chai_lab==0.6.1",
            "transformers==4.46.3",
            "biopython==1.84",
            "numpy==1.26.4",
        )
        .run_commands(
            "wget -q https://github.com/soedinglab/MMseqs2/releases/download/"
            "18-8cc5c/mmseqs-linux-gpu.tar.gz -O /tmp/mm.tar.gz",
            f"echo '{_MMSEQS_SHA256}  /tmp/mm.tar.gz' | sha256sum -c",
            "tar xzf /tmp/mm.tar.gz -C /opt",
            "ln -s /opt/mmseqs/bin/mmseqs /usr/local/bin/mmseqs",


            "git clone https://github.com/dauparas/ProteinMPNN.git"
            " /app/proteinmpnn && git -C /app/proteinmpnn checkout"
            " 8907e6671bfbfc92303b5f79c4b5e6ce47cdef57",
        )
        .env(_ENV)



        .pip_install("certifi==2026.10.18")
    )
    img = img.run_commands(_LEAVE_OUT_DISTRUSTED_CAS)
    vols = {
        "/weights/chai": modal.Volume.from_name(
            "claude-science-chai-weights", create_if_missing=True
        ),
    }
    return img, vols, dict(_ENV)



