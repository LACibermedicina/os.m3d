#!/usr/bin/env bash
# Instala ou atualiza o OS.m3d.pro na VPS (Ubuntu/Debian), convivendo com os outros apps m3d.pro.
# Uso (root), na pasta do repositório:
#   bash deploy/vps-preparar.sh --dominio os.m3d.pro [--email voce@exemplo.com] [--ip-admin "1.2.3.4 5.6.7.0/24"]
# Pode rodar quantas vezes quiser. Nunca mostra senhas na tela (os registros do GitHub Actions podem ser públicos).
#   1. escolhe portas livres acima de 1000 (só na 1ª vez; ficam em etc/m3d.env);
#   2. faz backup, troca o código, reinicia e confere; se não subir, volta à versão anterior;
#   3. configura nginx + HTTPS para DOMINIO, admin.DOMINIO e cada app publicado (APP.DOMINIO).
set -euo pipefail
[ "$(id -u)" -eq 0 ] || exec sudo -E bash "$0" "$@"
REPO="$(cd "$(dirname "$0")/.." && pwd)"; BASE="${M3D_BASE:-/opt/os.m3d}"; USUARIO=m3d-os; SERVICO=m3d-os
DOMINIO=""; EMAIL=""; ENV_COMUM=""; IP_ADMIN=""
while [ $# -gt 0 ]; do case "$1" in
  --dominio) DOMINIO="${2:-}"; shift 2 ;; --email) EMAIL="${2:-}"; shift 2 ;; --env-comum) ENV_COMUM="${2:-}"; shift 2 ;; --ip-admin) IP_ADMIN="${2:-}"; shift 2 ;;
  -h|--help) sed -n '2,9p' "$0"; exit 0 ;; *) echo "Opção desconhecida: $1" >&2; exit 2 ;; esac; done
[[ "$DOMINIO" =~ ^[a-z0-9.-]+\.[a-z]+$ ]] || { echo "Informe --dominio (ex.: --dominio os.m3d.pro)" >&2; exit 2; }
[[ "$IP_ADMIN" =~ ^[0-9a-fA-F.:/\ ]*$ && "$EMAIL" =~ ^[A-Za-z0-9@._+-]*$ ]] || { echo "--ip-admin ou --email inválido" >&2; exit 2; }
ok(){ printf '\033[32m✔\033[0m %s\n' "$*"; }; av(){ printf '\033[33m!\033[0m %s\n' "$*"; }; erro(){ printf '\033[31m✘\033[0m %s\n' "$*" >&2; }; titulo(){ printf '\n\033[1m== %s ==\033[0m\n' "$*"; }
export DEBIAN_FRONTEND=noninteractive
(cd "$REPO/m3d-os" && sha256sum -c --quiet SHA256SUMS) || { erro "Arquivos do repositório não conferem com m3d-os/SHA256SUMS"; exit 1; }
APP="$BASE/app"; DADOS="$BASE/data"; ENVF="$BASE/etc/m3d.env"; PY="$BASE/venv/bin/python"

titulo "Pré-requisitos"
FALTA=(); for p in curl:curl ss:iproute2 nginx:nginx certbot:certbot sqlite3:sqlite3 openssl:openssl python3:python3; do command -v "${p%%:*}" >/dev/null || FALTA+=("${p##*:}"); done
python3 -c 'import ensurepip' 2>/dev/null || FALTA+=(python3-venv)
if [ ${#FALTA[@]} -gt 0 ]; then
  # não derruba um proxy que já exista com outro programa
  if [[ " ${FALTA[*]} " == *" nginx "* ]] && command -v ss >/dev/null && ss -ltnH '( sport = :80 or sport = :443 )' | grep -q .; then erro "As portas 80/443 estão com outro programa que não é o nginx. Nada foi alterado."; exit 1; fi
  apt-get update -qq >/dev/null; apt-get install -y -qq "${FALTA[@]}" >/dev/null
fi
systemctl is-active --quiet nginx || systemctl enable --now nginx
python3 -c 'import sys; sys.exit(sys.version_info < (3,9))' || { erro "Python 3.9 ou superior é necessário"; exit 1; }
id "$USUARIO" >/dev/null 2>&1 || useradd --system --home-dir "$DADOS" --shell /usr/sbin/nologin "$USUARIO"
install -d -m 755 "$BASE"; install -d -m 700 "$BASE/etc" "$BASE/backups"; install -d -m 750 -o "$USUARIO" -g "$USUARIO" "$DADOS"
[ -x "$PY" ] || python3 -m venv "$BASE/venv"
"$PY" -c 'import cryptography' 2>/dev/null || "$PY" -m pip install --quiet --disable-pip-version-check 'cryptography>=42'
ok "Python, nginx e certbot"

titulo "Portas e configuração"
ler(){ { grep -E "^$1=" "$ENVF" 2>/dev/null || true; } | tail -1 | cut -d= -f2-; }
gravar(){ touch "$ENVF"; chmod 600 "$ENVF"; local t; t="$(mktemp "$BASE/etc/.env.XXXX")"; grep -vE "^$1=" "$ENVF" > "$t" || true; printf '%s=%s\n' "$1" "$2" >> "$t"; mv "$t" "$ENVF"; }
USADAS=" "; ocupada(){ [[ "$USADAS" == *" $1 "* ]] || ss -ltnH | awk '{print $4}' | grep -qE "[:.]$1\$" || grep -rqsE "127\.0\.0\.1:$1\b" /etc/nginx/ || grep -qsE "^PORT=$1\$" /opt/*/.env /opt/*/server/.env; }
porta(){ local v; v="$(ler "$1")"; if [ -z "$v" ]; then v="$2"; while ocupada "$v"; do v=$((v+1)); done; gravar "$1" "$v"; fi; USADAS="$USADAS$v "; printf -v "$3" '%s' "$v"; }
porta M3D_HUB_PORT 3200 P_HUB; porta M3D_HUB_API_PORT 3201 P_INT; porta M3D_ADMIN_PORT 3202 P_ADM; porta M3D_API_PORT 8700 P_API
[ -n "$(ler M3D_SECRET)" ] || gravar M3D_SECRET "$(openssl rand -hex 32)"
[ -n "$(ler M3D_VAULT_HEX)" ] || { [ ! -s "$DADOS/m3d.db" ] || { erro "Há um banco em $DADOS, mas falta M3D_VAULT_HEX em $ENVF. Restaure a chave do backup."; exit 1; }; gravar M3D_VAULT_HEX "$(openssl rand -hex 32)"; }
for kv in "M3D_DB=$DADOS/m3d.db" "M3D_PKI_DIR=$DADOS/pki" "M3D_APPS_DIR=$DADOS/apps" "M3D_SVC_DIR=$DADOS/services" "M3D_CERT=$DADOS/pki/server.crt" "M3D_KEY=$DADOS/pki/server.key" "M3D_CA=$DADOS/pki/ca.crt" \
  "M3D_PUBLIC_URL=https://$DOMINIO:$P_API" "M3D_ADMIN_BIND=127.0.0.1" "M3D_API_BIND=0.0.0.0" "M3D_HUB_URL=https://$DOMINIO" "M3D_HUB_BIND=127.0.0.1" "M3D_HUB_PLAIN=1" "M3D_HUB_TRUST_PROXY=1"; do gravar "${kv%%=*}" "${kv#*=}"; done
[ -n "$(ler M3D_ALLOW_APP_INSTALL)" ] || gravar M3D_ALLOW_APP_INSTALL 1
ok "Só local: hub $P_HUB, API interna $P_INT, console $P_ADM · pública: API das estações $P_API"
[ -x /usr/local/bin/m3d-env ] || install -m 755 "$REPO/deploy/m3d-env.sh" /usr/local/bin/m3d-env
if [ -n "$ENV_COMUM" ] && [ -f "$ENV_COMUM" ]; then /usr/local/bin/m3d-env carregar "$ENV_COMUM" >/dev/null && ok "Credenciais comuns atualizadas"; rm -f "$ENV_COMUM"; fi

titulo "Backup e código"
install -m 755 "$REPO/deploy/backup.sh" /usr/local/bin/m3d-os-backup; install -m 755 "$REPO/deploy/subdominios.sh" /usr/local/bin/m3d-os-subdominios
if [ -s "$DADOS/m3d.db" ]; then M3D_BASE="$BASE" /usr/local/bin/m3d-os-backup && ok "Backup feito em $BASE/backups"; fi
rm -rf "$APP.novo"; cp -r "$REPO/m3d-os/componentes" "$APP.novo"; cp "$REPO/m3d-os/VERSION" "$APP.novo/"; chown -R root:root "$APP.novo"; chmod -R u=rwX,go=rX "$APP.novo"
rm -rf "$APP.anterior"; [ -d "$APP" ] && mv "$APP" "$APP.anterior"; mv "$APP.novo" "$APP"
como(){ ( set -a; . "$ENVF"; set +a; cd "$DADOS"; exec setpriv --reuid "$USUARIO" --regid "$USUARIO" --clear-groups env HOME="$DADOS" PYTHONDONTWRITEBYTECODE=1 "$@" ); }
[ -f "$DADOS/pki/ca.crt" ] || { como "$PY" "$APP/m3d_pki.py" init "$DADOS/pki"; como "$PY" "$APP/m3d_pki.py" server "$DADOS/pki" "$DOMINIO"; ok "Certificados das estações criados"; }
CRED=/root/os.m3d-admin.txt
if [ ! -f "$DADOS/m3d.db" ]; then ( umask 077; como "$PY" "$APP/m3d_server.py" --init-admin admin > "$CRED" ); ok "Administrador criado. Senha e 2FA em $CRED (leia na VPS e apague)"; fi

cat > "/etc/systemd/system/$SERVICO.service" <<UNIT
[Unit]
Description=OS.m3d.pro (hub, console e API)
After=network-online.target
Wants=network-online.target

[Service]
User=$USUARIO
WorkingDirectory=$DADOS
EnvironmentFile=$ENVF
# credenciais comuns a todos os apps m3d.pro (m3d-env); carregadas por último, prevalecem
EnvironmentFile=-/etc/m3d/comum.env
Environment=HOME=$DADOS PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
ExecStart=$PY $APP/m3d_server.py
Restart=always
RestartSec=3
NoNewPrivileges=yes
ProtectSystem=strict
ProtectHome=yes
PrivateTmp=yes
InaccessiblePaths=-/etc/m3d $BASE/etc $BASE/backups
ReadWritePaths=$DADOS

[Install]
WantedBy=multi-user.target
UNIT
saudavel(){ for _ in $(seq 1 20); do curl -fsS --max-time 3 -H "Host: $DOMINIO" "http://127.0.0.1:$P_HUB/health" >/dev/null 2>&1 && curl -fsSk --max-time 3 "https://127.0.0.1:$P_ADM/" >/dev/null 2>&1 && return 0; sleep 1; done; return 1; }
systemctl daemon-reload; systemctl enable "$SERVICO" >/dev/null 2>&1; systemctl restart "$SERVICO"
if saudavel; then ok "Versão $(cat "$APP/VERSION") no ar"; else
  erro "A versão nova não respondeu (journalctl -u $SERVICO -n 50)"
  if [ -d "$APP.anterior" ]; then rm -rf "$APP"; mv "$APP.anterior" "$APP"; systemctl restart "$SERVICO"; saudavel && av "Voltei para a versão $(cat "$APP/VERSION")"; fi; exit 1; fi

titulo "nginx e HTTPS"
printf 'DOMINIO=%s\nEMAIL=%s\nBASE=%s\nIP_ADMIN="%s"\n' "$DOMINIO" "$EMAIL" "$BASE" "$IP_ADMIN" > "$BASE/etc/proxy.conf"; chmod 600 "$BASE/etc/proxy.conf"
/usr/local/bin/m3d-os-subdominios "$BASE/etc/proxy.conf"
printf '[Unit]\nDescription=OS.m3d.pro: nginx e HTTPS dos apps publicados\n[Service]\nType=oneshot\nExecStart=/usr/local/bin/m3d-os-subdominios %s\n' "$BASE/etc/proxy.conf" > "/etc/systemd/system/$SERVICO-subdominios.service"
printf '[Unit]\nDescription=Verifica apps publicados a cada minuto\n[Timer]\nOnBootSec=1min\nOnUnitActiveSec=1min\n[Install]\nWantedBy=timers.target\n' > "/etc/systemd/system/$SERVICO-subdominios.timer"
systemctl daemon-reload; systemctl enable --now "$SERVICO-subdominios.timer" >/dev/null 2>&1
printf '10 4 * * * root M3D_BASE=%s /usr/local/bin/m3d-os-backup >> /var/log/m3d-os-backup.log 2>&1\n' "$BASE" > /etc/cron.d/m3d-os-backup; chmod 644 /etc/cron.d/m3d-os-backup
if command -v ufw >/dev/null && ufw status | grep -q "Status: active"; then ufw allow "$P_API/tcp" >/dev/null; ufw allow 80/tcp >/dev/null; ufw allow 443/tcp >/dev/null; ok "ufw: 80, 443 e $P_API liberadas"; fi

titulo "Conferência"
if curl -fsS --max-time 15 "https://$DOMINIO/health" >/dev/null 2>&1; then ok "https://$DOMINIO no ar"; else av "Instalado, mas https://$DOMINIO ainda não abre. Aponte $DOMINIO e *.$DOMINIO (registro A) para esta VPS; o HTTPS é emitido sozinho em até 1 minuto depois."; fi
ok "Painel: https://$DOMINIO · Console: https://admin.$DOMINIO · Estações: https://$DOMINIO:$P_API"
