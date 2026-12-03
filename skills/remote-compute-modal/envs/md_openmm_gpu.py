"""OpenMM molecular dynamics — explicit/implicit-solvent MD + MM-GBSA on CUDA.

conda-forge via micromamba: OpenMM's CUDA platform plugin is a compiled
extension linked against a specific cudatoolkit and only ships there (the
PyPI wheel is CPU/OpenCL-only). cudatoolkit=11.8 is the pin the reference
campaign verified end-to-end (platforms=['Reference','CPU','CUDA'] on A10G).
"""

import modal

META = {
    "packages": ["openmm", "openmmforcefields", "pdbfixer", "mdtraj", "openff-toolkit"],
    "gpu_default": "A100",




    "egress_domains": [],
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
        modal.Image.micromamba(python_version="3.11")
        .micromamba_install(
            "openmm=8.2.0",
            "openmmforcefields=0.15.1",
            "pdbfixer=1.12",
            "mdtraj=1.11.1",
            "openff-toolkit=0.18.0",
            "cudatoolkit=11.8",
            "numpy=2.4.6",



            "certifi==2026.10.18",
            "ca-certificates==2026.10.18",
            channels=["conda-forge"],
        )






        .run_commands(
            "ln -sf /opt/conda/bin/python /usr/local/bin/python && "
            "ln -sf /opt/conda/bin/python3 /usr/local/bin/python3 && "
            "python -c 'import openmm, pdbfixer, mdtraj, openmmforcefields, "
            "openff.toolkit; print(openmm.Platform.getNumPlatforms())'"
        )
    )
    img = img.run_commands(_LEAVE_OUT_DISTRUSTED_CAS)


    return img, {}, {}
