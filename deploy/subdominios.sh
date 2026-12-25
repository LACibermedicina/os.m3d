#!/usr/bin/env bash
# Mantém o nginx e os certificados do painel, do console e de cada app do marketplace. Roda a cada minuto (systemd timer).
# Só recarrega o nginx quando algo muda e desfaz a mudança se a configuração não for válida.
set -euo pipefail
. "${1:-/opt/os.m3d/etc/proxy.conf}"
exec 9>/run/m3d-os-subdominios.lock; flock -n 9 || exit 0
LE="${LE_DIR:-/etc/letsencrypt/live}"; ESTADO="$BASE/etc/certificados"; mkdir -p "$ESTADO" /var/www/html
if [ -d /etc/nginx/sites-available ]; then CONF="/etc/nginx/sites-available/$DOMINIO.conf"; LINK="/etc/nginx/sites-enabled/$DOMINIO.conf"; else CONF="/etc/nginx/conf.d/$DOMINIO.conf"; LINK=""; fi
lerenv(){ grep -E "^$1=" "$BASE/etc/m3d.env" | tail -1 | cut -d= -f2-; }
P_HUB="$(lerenv M3D_HUB_PORT)"; P_ADM="$(lerenv M3D_ADMIN_PORT)"
# nomes vindos do banco são conferidos de novo: este script roda como root
APPS="$(sqlite3 -readonly -cmd '.timeout 5000' "$BASE/data/m3d.db" "SELECT h.subdomain FROM hub_apps h JOIN apps a ON a.id=h.id WHERE h.status<>'suspended' ORDER BY 1" | grep -xE '[a-z0-9]([a-z0-9-]{0,30}[a-z0-9])?' | grep -vx admin || true)"
IP="$(cat "$ESTADO/ip" 2>/dev/null || true)"
if [ -z "$IP" ] || [ -n "$(find "$ESTADO/ip" -mmin +60 2>/dev/null)" ]; then IP="$(curl -fsS4 --max-time 6 https://api.ipify.org 2>/dev/null || hostname -I | awk '{print $1}')"; echo "$IP" > "$ESTADO/ip"; fi
cobre(){ [ -f "$LE/$DOMINIO/fullchain.pem" ] && openssl x509 -in "$LE/$DOMINIO/fullchain.pem" -noout -ext subjectAltName 2>/dev/null | grep -qF "DNS:*.$DOMINIO"; }   # certificado curinga, se houver
cert(){ if [ "$1" != "$DOMINIO" ] && cobre; then echo "$LE/$DOMINIO"; else echo "$LE/$1"; fi; }
V6=""; [ -f /proc/net/if_inet6 ] && V6=1      # sem IPv6 no sistema, "listen [::]" impede o nginx de subir
gerar(){ local http2="$1" h d up
  echo "# OS.m3d.pro — gerado por m3d-os-subdominios; não edite (é regravado)"
  echo "map \$http_upgrade \$m3d_os_conexao { default upgrade; '' close; }"
  for h in "$DOMINIO" "admin.$DOMINIO" $(for s in $APPS; do echo "$s.$DOMINIO"; done); do
    d="$(cert "$h")"; up="http://127.0.0.1:$P_HUB"; [ "$h" = "admin.$DOMINIO" ] && up="https://127.0.0.1:$P_ADM"
    echo "server { listen 80;${V6:+ listen [::]:80;} server_name $h;"
    echo "    location /.well-known/acme-challenge/ { root /var/www/html; }"
    if [ ! -f "$d/fullchain.pem" ]; then echo "    location / { default_type text/plain; charset utf-8; return 503 'Preparando o HTTPS deste endereco. Tente de novo em instantes.'; } }"; continue; fi
    echo "    location / { return 301 https://\$host\$request_uri; } }"
    if [ "$http2" = novo ]; then echo "server { listen 443 ssl;${V6:+ listen [::]:443 ssl;} http2 on; server_name $h;"; else echo "server { listen 443 ssl http2;${V6:+ listen [::]:443 ssl http2;} server_name $h;"; fi
    echo "    ssl_certificate $d/fullchain.pem; ssl_certificate_key $d/privkey.pem;"
    [ -f /etc/letsencrypt/options-ssl-nginx.conf ] && echo "    include /etc/letsencrypt/options-ssl-nginx.conf;"
    echo "    access_log /var/log/nginx/os.m3d.access.log;"
    if [ "$h" = "admin.$DOMINIO" ]; then echo "    client_max_body_size 1100m;"; for i in $IP_ADMIN; do echo "    allow $i;"; done; [ -n "$IP_ADMIN" ] && echo "    deny all;"; else echo "    client_max_body_size 210m;"; fi
    if [ "$h" = "$DOMINIO" ]; then
      echo "    location = /console { return 301 /console/; }"
      echo "    location /console/ { proxy_pass https://127.0.0.1:$P_ADM/; proxy_ssl_protocols TLSv1.3; proxy_http_version 1.1; proxy_set_header Host \$host;"
      echo "        proxy_set_header X-Real-IP \$remote_addr; proxy_set_header X-Forwarded-For \$remote_addr; proxy_set_header X-Forwarded-Proto \$scheme;"
      echo "        client_max_body_size 1100m; proxy_request_buffering off; proxy_buffering off; proxy_read_timeout 300s;"
      for i in $IP_ADMIN; do echo "        allow $i;"; done; [ -n "$IP_ADMIN" ] && echo "        deny all;"
      echo "    }"
    fi
    cat <<BLOCO
    location / {
        proxy_pass $up;
        proxy_ssl_protocols TLSv1.3;
        proxy_http_version 1.1;
        proxy_set_header Host \$host;
        proxy_set_header Upgrade \$http_upgrade;
        proxy_set_header Connection \$m3d_os_conexao;
        proxy_set_header X-Real-IP \$remote_addr;
        proxy_set_header X-Forwarded-For \$remote_addr;
        proxy_set_header X-Forwarded-Proto \$scheme;
        proxy_request_buffering off;
        proxy_buffering off;
        proxy_read_timeout 300s;
    }
}
BLOCO
  done; }
aplicar(){ local novo; novo="$(mktemp)"; gerar novo > "$novo"
  if cmp -s "$novo" "$CONF" || { gerar antigo | cmp -s - "$CONF"; }; then rm -f "$novo"; return 0; fi
  [ -f "$CONF" ] && cp "$CONF" "$ESTADO/nginx.anterior" || rm -f "$ESTADO/nginx.anterior"
  cat "$novo" > "$CONF"; rm -f "$novo"; [ -n "$LINK" ] && ln -sf "$CONF" "$LINK"
  nginx -t >/dev/null 2>&1 || gerar antigo > "$CONF"
  if nginx -t 2>"$ESTADO/nginx.erro"; then systemctl reload nginx; echo "✔ nginx atualizado: $(grep -c 'listen 80;' "$CONF") endereços"
  else if [ -f "$ESTADO/nginx.anterior" ]; then cp "$ESTADO/nginx.anterior" "$CONF"; else rm -f "$CONF" ${LINK:+"$LINK"}; fi; echo "✘ configuração do nginx recusada; mantive a anterior:" >&2; cat "$ESTADO/nginx.erro" >&2; return 1; fi; }
aplicar
# Let's Encrypt tem limite semanal por domínio, dividido com os outros apps m3d.pro: no máximo 10 pedidos por dia, e espera 6 h após falha
n=0; for h in "$DOMINIO" "admin.$DOMINIO" $(for s in $APPS; do echo "$s.$DOMINIO"; done); do
  [ -f "$(cert "$h")/fullchain.pem" ] && continue
  [ -n "$(find "$ESTADO/falha-$h" -mmin -360 2>/dev/null)" ] && continue
  [ "$(find "$ESTADO" -name 'pedido-*' -mmin -1440 | wc -l)" -lt 10 ] || { echo "! limite diário de certificados atingido"; break; }
  [ "$( { getent ahostsv4 "$h" || true; } | awk 'NR==1{print $1}')" = "$IP" ] || continue
  touch "$ESTADO/pedido-$h"; if [ -n "$EMAIL" ]; then M=(-m "$EMAIL"); else M=(--register-unsafely-without-email); fi
  if certbot certonly --webroot -w /var/www/html -d "$h" --non-interactive --agree-tos --deploy-hook 'systemctl reload nginx' "${M[@]}" >"$ESTADO/certbot.log" 2>&1; then echo "✔ HTTPS de $h"; rm -f "$ESTADO/falha-$h"; n=$((n+1)); else echo "! certificado de $h falhou (veja $ESTADO/certbot.log)"; touch "$ESTADO/falha-$h"; fi
done
if [ "$n" -gt 0 ]; then aplicar; fi
