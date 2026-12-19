#!/usr/bin/env bash
# Grava uma configuração só deste app e reinicia. Uso (root, na VPS): bash deploy/definir.sh STRIPE_WEBHOOK_SECRET
# As chaves do Stripe, Mercado Pago etc. são comuns a todos os apps: use m3d-env definir CHAVE.
set -euo pipefail; F=/opt/os.m3d/etc/m3d.env; K="${1:-}"
case "$K" in STRIPE_WEBHOOK_SECRET|PAYMENT_PROVIDER|M3D_ALLOW_APP_INSTALL) ;; *) echo "Opções: STRIPE_WEBHOOK_SECRET, PAYMENT_PROVIDER, M3D_ALLOW_APP_INSTALL" >&2; exit 2 ;; esac
read -r -s -p "Valor de $K (não aparece; Enter cancela): " V </dev/tty; echo; [ -n "$V" ] || { echo "Nada alterado."; exit 0; }
T="$(mktemp /opt/os.m3d/etc/.env.XXXX)"; grep -vE "^$K=" "$F" > "$T" || true; printf '%s=%s\n' "$K" "$V" >> "$T"; mv "$T" "$F"; systemctl restart m3d-os; echo "✔ $K gravado e serviço reiniciado"
