"""ColabFold 1.6.1 + jax 0.5.x/cu12 (PyPI plugin model — no version archaeology)."""

import modal

META = {
    "packages": ["colabfold", "jax", "alphafold"],
    "gpu_default": "A100",





    "egress_domains": ["api.colabfold.com"],
}

_ENV = {
    "JAX_COMPILATION_CACHE_DIR": "/root/.cache/jax",
    "TF_FORCE_UNIFIED_MEMORY": "0",
    "XLA_PYTHON_CLIENT_MEM_FRACTION": "0.95",
    "JAX_PLATFORMS": "cuda",
}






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
        .apt_install("aria2")
        .pip_install(
            "colabfold[alphafold-minus-jax]==1.6.1",
            "jax==0.5.3",




            "jax-cuda12-plugin[with-cuda]==0.5.3",
        )






        .run_commands(
            "python3 -c 'import colabfold.batch as b; print(b.__file__)' | "
            "xargs sed -i "
            '-e \'s/TF_FORCE_UNIFIED_MEMORY"] = "1"/TF_FORCE_UNIFIED_MEMORY"] = "0"/\' '
            '-e \'s/XLA_PYTHON_CLIENT_MEM_FRACTION"] = "4.0"/XLA_PYTHON_CLIENT_MEM_FRACTION"] = "0.95"/\''
        )
        .env(_ENV)



        .pip_install("certifi==2026.10.18")
    )
    img = img.run_commands(_LEAVE_OUT_DISTRUSTED_CAS)
    vols = {
        "/root/.cache/colabfold": modal.Volume.from_name(
            "claude-science-colabfold-weights", create_if_missing=True
        ),
        "/root/.cache/jax": modal.Volume.from_name(
            "claude-science-colabfold-jax-cache", create_if_missing=True
        ),
    }
    return img, vols, dict(_ENV)



HYDRATE = ("python", "-m", "colabfold.download")
