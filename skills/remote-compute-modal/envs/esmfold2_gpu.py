"""Biohub ESMFold2 / ESMC stack (esmfold2 skill family).

Standalone because esm needs python >=3.12 and every other proteomics env
is python 3.11.

Every == pin below equalled the pip freeze of the build made on Modal on
2026-10-16, except certifi, pinned later to a release with none of the root
certificates Claude Science distrusts, and brotli, raised to 1.2.1 for the
CVE-2026-111497 decoder fix. Most of what the pins pull in is not pinned, so a
later build may resolve newer ones.

esm 3.4.0 needs torch 2.11, whose PyPI wheel is a CUDA 13.0 build, so the GPU
host needs NVIDIA driver 580 or newer.

flash-attn is deliberately NOT installed: when last measured, on Biohub's former
transformers fork, the trunk speedup came from the Triton fused backend
(set_kernel_backend("fused"); the kernels ship inside esm, Triton with the GPU
torch wheel) and flash-attn added none. Skipping it also lets this build on
Modal's CPU build infra (no nvcc compile fallback risk).
"""

import modal

META = {
    "packages": ["esm", "transformers", "torch"],
    "gpu_default": "A100-80GB",


    "egress_domains": [],
}





_ESM_PIN = "esm==3.4.0"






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
            "nvidia/cuda:12.4.1-devel-ubuntu22.04", add_python="3.12"
        )


        .pip_install("torch==2.11.0")



        .pip_install(

            "accelerate==1.15.0",
            "attrs==26.1.0",
            "biopython==1.88",
            "biotite==1.7.1",
            "boto3==1.43.98",


            "brotli==1.2.1",
            "cloudpathlib==0.25.0",


            "cuequivariance-ops-torch-cu13==0.11.1",
            "cuequivariance-torch==0.11.1",
            "dna_features_viewer==3.1.5",
            "einops==0.8.2",
            "httpx==0.28.1",


            "huggingface_hub==0.36.2",
            "ipython==9.17.1",
            "ipywidgets==8.1.9",
            "msgpack-numpy==0.4.8",
            "pandas==3.0.6",
            "py3Dmol==2.5.5",
            "pydssp==0.9.1",
            "pygtrie==2.6.2",
            "rdkit==2026.3.6",
            "safetensors==0.8.0",
            "scikit-learn==1.9.1",
            "tenacity==9.1.4",
            "transformers==4.57.6",
            "zstd==1.5.7.2",


            "cuequivariance==0.11.1",
            "numpy==2.5.3",
            "networkx==3.6.1",
            "tokenizers==0.22.2",
            "regex==2026.9.10",
            "packaging==26.3",
            "filelock==3.32.3",
            "pyyaml==6.0.3",
            "typing_extensions==4.16.0",


            "hf-xet==1.7.0",
            _ESM_PIN,
        )










        .env({"HF_HOME": "/datavol_esm/hf", "HF_HUB_OFFLINE": "1"})





        .pip_install("certifi==2026.10.18")
    )
    img = img.run_commands(_LEAVE_OUT_DISTRUSTED_CAS)
    vols = {
        "/datavol_esm": modal.Volume.from_name(
            "claude-science-esm-cache", create_if_missing=True
        ),
    }
    return img, vols, {"HF_HOME": "/datavol_esm/hf", "HF_HUB_OFFLINE": "1"}
























HYDRATE = (
    "env",
    "HF_HUB_OFFLINE=0",
    "python",
    "-c",
    "from huggingface_hub import snapshot_download\n"
    "from huggingface_hub.constants import HF_HUB_CACHE\n"
    "import pathlib\n"
    "pins = {\n"
    "  'biohub/ESMFold2':      '1ebf0e3481a5184eb6171d40615c79e384b48796',\n"
    "  'biohub/ESMFold2-Fast': 'b28d8ace5e05e61e5bec1e6820cfd3e221819d12',\n"
    "  'biohub/ESMC-6B':       '45b0fa5d7fb06faefbd5e3b89bdcef35d564e79a',\n"
    "}\n"
    "for repo, sha in pins.items():\n"
    "  snapshot_download(repo, revision=sha)\n"
    "  d = pathlib.Path(HF_HUB_CACHE, 'models--' + repo.replace('/', '--'), 'refs')\n"
    "  d.mkdir(parents=True, exist_ok=True)\n"
    "  (d / 'main').write_text(sha)\n",
)
