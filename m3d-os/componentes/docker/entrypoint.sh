#!/bin/sh
# Prepara PKI e banco de TESTE na primeira execução e inicia o m3d-server.
set -e
APP=${M3D_APP:-/app}; DATA=${M3D_DATA:-/data}; HOST=${M3D_HOST:-localhost}
export M3D_DB=$DATA/m3d.db; cd "$APP"; mkdir -p "$DATA"
[ -f "$DATA/pki/ca.crt" ] || { python3 m3d_pki.py init "$DATA/pki"; python3 m3d_pki.py server "$DATA/pki" "$HOST" m3d.localhost "*.m3d.localhost"; }
if [ ! -f "$M3D_DB" ]; then
  M3D_ADMIN_PASSWORD="${TEST_ADMIN_PASSWORD:-Teste-2fa-2026!}" M3D_ADMIN_TOTP="${TEST_ADMIN_TOTP:-45DXHO2IQQCGYC4K}" python3 m3d_server.py --init-admin teste
  python3 - <<'PY'
import m3d_server as S
S.init(); c = S.db()
for n, ap in (("ana", ["agenda","chat","mapa","estoque"]), ("bruno", ["os","rede","tickets","cofre","metricas","chat"]), ("carla", ["agenda","chat"])): S.set_user(c, n, "demo1234", ap)
PY
fi
export M3D_CERT=$DATA/pki/server.crt M3D_KEY=$DATA/pki/server.key
[ "${M3D_MTLS:-0}" = "1" ] && export M3D_CA=$DATA/pki/ca.crt
exec python3 -u m3d_server.py
