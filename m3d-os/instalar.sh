#!/bin/sh
# Ponto de entrada (Linux/macOS). Edite plano.json e execute:  sudo ./instalar.sh
cd "$(dirname "$0")"
for p in python3 python; do command -v $p >/dev/null 2>&1 && $p -c 'import sys; sys.exit(sys.version_info < (3, 9))' 2>/dev/null && exec $p m3d_setup.py "$@"; done
echo "Python 3.9+ é necessário (Linux: apt install python3 | macOS: brew install python)"; exit 1
