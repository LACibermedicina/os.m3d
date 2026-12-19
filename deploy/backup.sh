#!/usr/bin/env bash
# Backup do OS.m3d.pro: banco, chaves e dados dos apps. Guarda 14 cópias em BASE/backups (só root).
# O arquivo contém a chave do cofre: ao copiar para fora da VPS, criptografe.
set -euo pipefail; umask 077
BASE="${M3D_BASE:-/opt/os.m3d}"; T="$(mktemp -d)"; trap 'rm -rf "$T"' EXIT
sqlite3 -cmd '.timeout 15000' "$BASE/data/m3d.db" ".backup '$T/m3d.db'"; cp -a "$BASE/etc" "$T/etc"
D=(); for d in pki apps services/apps services/data; do [ -e "$BASE/data/$d" ] && D+=("$d"); done
tar czf "$BASE/backups/.parcial" -C "$T" m3d.db etc -C "$BASE/data" "${D[@]}"; mv "$BASE/backups/.parcial" "$BASE/backups/os.m3d-$(date +%Y%m%d-%H%M%S).tar.gz"
ls -1t "$BASE"/backups/os.m3d-*.tar.gz | tail -n +15 | xargs -r rm -f
