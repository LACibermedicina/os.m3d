#!/usr/bin/env bash
# Regrava os SHA256SUMS depois de mudar arquivos do projeto.
set -euo pipefail; cd "$(dirname "$0")/.."; find . -name __pycache__ -type d -prune -exec rm -rf {} +
(cd m3d-os && find componentes m3d_setup.py instalar.sh instalar.bat -type f | LC_ALL=C sort | xargs sha256sum > SHA256SUMS)
find . -type f ! -path ./SHA256SUMS ! -path './.git/*' | LC_ALL=C sort | tr '\n' '\0' | xargs -0 sha256sum > SHA256SUMS; echo "✔ checksums atualizados"
