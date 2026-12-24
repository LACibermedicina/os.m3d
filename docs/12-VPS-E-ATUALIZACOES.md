# VPS e atualizações pelo GitHub

O repositório `LACibermedicina/os.m3d` é a fonte das atualizações. Cada push na `main` roda os testes e, se passarem, publica na VPS `159.223.22.82`, no mesmo modelo do APPet.

## Preparar uma vez

1. **DNS (Hostinger):** crie dois registros A para `159.223.22.82`: `os` e `*.os`. Remova os registros antigos de `os` (A, AAAA, ALIAS ou CNAME), se houver.
2. **GitHub:** em Settings, Secrets and variables, Actions, crie o segredo `VPS_SSH_KEY` com a mesma chave usada no APPet.
3. Rode Actions, **Publicar na VPS**, Run workflow.
4. Na VPS, leia `/root/os.m3d-admin.txt` (senha e 2FA do console), cadastre o 2FA no celular e apague o arquivo.
5. Se a DigitalOcean tiver um Cloud Firewall, libere a porta da API das estações mostrada no fim da publicação.

Sem o GitHub Actions, rode na VPS: `git clone https://github.com/LACibermedicina/os.m3d /opt/os.m3d/repo && bash /opt/os.m3d/repo/deploy/vps-preparar.sh --dominio os.m3d.pro`

## Portas

O script escolhe portas livres acima de 1000 na primeira vez e as mantém. Ele pula portas em uso, citadas no nginx ou reservadas no `.env` de outros apps.

| Serviço | Procura a partir de | Acesso |
|---|---|---|
| Painel e apps | 3200 | Só local; o nginx publica em https://os.m3d.pro |
| API interna dos apps | 3201 | Só local |
| Console | 3202 | Só local; o nginx publica em https://admin.os.m3d.pro |
| API das estações (mTLS) | 8700 | Pública, com certificado próprio |

As portas 80 e 443 continuam com o nginx, divididas por nome com os outros apps.

## Subdomínios dos apps

Um verificador roda a cada minuto. Quando um app entra no marketplace, ele cria o endereço no nginx e emite o certificado. O limite é de 10 certificados por dia, porque a cota do Let's Encrypt é dividida entre todos os apps de `m3d.pro`. Um certificado curinga de `*.os.m3d.pro` instalado em `/etc/letsencrypt/live/os.m3d.pro` é usado automaticamente.

## Pagamentos

O hub usa as mesmas variáveis do APPet, vindas de `/etc/m3d/comum.env`: `STRIPE_SECRET_KEY`, `STRIPE_PMC_TEST`, `STRIPE_PMC_LIVE` ou `MERCADOPAGO_ACCESS_TOKEN`. `PAYMENT_PROVIDER` escolhe entre `stripe` (padrão) e `mercadopago`.

1. Confira com `m3d-env` se as chaves estão no arquivo comum. Se estiverem só no APPet: `m3d-env importar /opt/appet/server/.env` e `systemctl restart m3d-os`.
2. No Stripe, crie um webhook para `https://os.m3d.pro/api/pay/webhook/stripe` com os eventos `checkout.session.completed`, `checkout.session.async_payment_succeeded`, `checkout.session.expired`, `charge.refunded` e `charge.dispute.funds_withdrawn`.
3. Grave o segredo dele na VPS: `bash /opt/os.m3d/repo/deploy/definir.sh STRIPE_WEBHOOK_SECRET`.
4. No console, em **Créditos TM3D**, revise os pacotes (vêm com a tabela do APPet, ocultos) e clique em **Vender**.

Sem webhook, o crédito entra quando a pessoa volta ao painel ou na conferência a cada 10 minutos; reembolsos, porém, dependem dele.

## Senha temporária do console

Na VPS, como root, crie uma senha temporária para o `admin`:

```
( set -a; . /opt/os.m3d/etc/m3d.env; set +a; cd /opt/os.m3d/data; read -rsp "Senha temporária: " M3D_ADMIN_PASSWORD </dev/tty; echo; export M3D_ADMIN_PASSWORD
  setpriv --reuid m3d-os --regid m3d-os --clear-groups /opt/os.m3d/venv/bin/python /opt/os.m3d/app/m3d_server.py --temp-admin admin )
```

Ela vale por 48 horas e só pelo túnel SSH (`ssh -L PORTA:127.0.0.1:PORTA root@VPS` e `https://localhost:PORTA`, com a porta do console). No primeiro acesso, o console pede a senha definitiva, com 12 caracteres ou mais, e ativa o 2FA. Depois disso, a temporária deixa de valer.

## Operar

| Tarefa | Comando na VPS |
|---|---|
| Estado e registros | `systemctl status m3d-os` e `journalctl -u m3d-os -n 100` |
| Backup agora | `m3d-os-backup` (diário às 04:10, 14 cópias em `/opt/os.m3d/backups`) |
| Restringir o console por IP | variável `IP_ADMIN` no GitHub, ou `--ip-admin` no script |
| Versão | `cat /opt/os.m3d/app/VERSION` |

Antes de cada atualização há um backup. Se a versão nova não responder, o script volta ao código anterior e a publicação aparece como falha. O banco não é revertido.

O backup contém a chave do cofre e as configurações: ao copiar para fora da VPS, criptografe.
