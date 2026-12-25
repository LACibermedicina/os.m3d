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

## Entrar com Google, Microsoft, Apple ou e-mail

Cada botão do painel aparece quando o provedor está configurado em `/opt/os.m3d/etc/m3d.env` (reinicie com `systemctl restart m3d-os`). Em todos, o endereço de retorno é `https://os.m3d.pro/auth/PROVEDOR/callback`, com `google`, `microsoft` ou `apple`.

| Provedor | Onde criar | Variáveis |
|---|---|---|
| Google | Google Cloud Console, Credenciais, ID do cliente OAuth (aplicativo da Web) | `M3D_GOOGLE_CLIENT_ID`, `M3D_GOOGLE_CLIENT_SECRET` |
| Microsoft | Portal do Azure, Registros de aplicativo (contas pessoais e corporativas) | `M3D_MS_CLIENT_ID`, `M3D_MS_CLIENT_SECRET` |
| Apple | Apple Developer (conta paga): Services ID com Sign in with Apple e uma chave .p8 | `M3D_APPLE_CLIENT_ID` (Services ID), `M3D_APPLE_TEAM_ID`, `M3D_APPLE_KEY_ID`, `M3D_APPLE_KEY` (caminho do .p8, legível pelo usuário `m3d-os`) |
| E-mail | Qualquer serviço SMTP (Hostinger, SendGrid, Amazon SES) | `M3D_SMTP_HOST`, `M3D_SMTP_PORT`, `M3D_SMTP_USER`, `M3D_SMTP_PASS`, `M3D_SMTP_FROM` |

Sem SMTP, o botão de e-mail leva ao login por senha.

**Quem pode entrar:** com `M3D_HUB_CADASTRO=aberto` (padrão), qualquer pessoa cria uma conta e vê só os apps públicos. Com `convite`, só entra quem tiver o e-mail cadastrado no console, em Usuários, botão E-mail.

Google, Apple e o link por e-mail ligam a pessoa à conta que tem o mesmo e-mail. A Microsoft não confirma o e-mail, então ela sempre cria uma conta nova; para usá-la numa conta existente, a pessoa entra e usa "Conectar Microsoft", em Meus dados.

## Senha temporária do console

Na VPS, como root, crie uma senha temporária para o `admin`:

```
( set -a; . /opt/os.m3d/etc/m3d.env; set +a; cd /opt/os.m3d/data; read -rsp "Senha temporária: " M3D_ADMIN_PASSWORD </dev/tty; echo; export M3D_ADMIN_PASSWORD
  setpriv --reuid m3d-os --regid m3d-os --clear-groups /opt/os.m3d/venv/bin/python /opt/os.m3d/app/m3d_server.py --temp-admin admin )
```

Para um primeiro acesso sem senha, troque `read …` por nada e use `--temp-admin NOME --sem-senha`. Nos dois casos, a entrada vale por 48 horas e só pelo túnel SSH (`ssh -L PORTA:127.0.0.1:PORTA root@VPS` e `https://localhost:PORTA`, com a porta do console). No primeiro acesso, o console pede a senha definitiva, com 12 caracteres ou mais, e ativa o 2FA. Depois disso, a temporária deixa de valer.

## Link de primeiro acesso

Para entrar pelo celular sem túnel, gere um link de uso único. No seu computador: `python3 -c "import secrets;print(secrets.token_urlsafe(32))"` (guarde o resultado). Na VPS, informe só o SHA-256 dele:

```
H=$(printf %s 'TOKEN' | sha256sum | cut -d' ' -f1)
( set -a; . /opt/os.m3d/etc/m3d.env; set +a; cd /opt/os.m3d/data
  setpriv --reuid m3d-os --regid m3d-os --clear-groups /opt/os.m3d/venv/bin/python /opt/os.m3d/app/m3d_server.py --link-admin root@m3d.pro $H )
```

Abra `https://os.m3d.pro/console/#primeiro=TOKEN`. O link vale 24 horas e deixa de funcionar quando a senha definitiva é criada. O console também abre em `https://os.m3d.pro/console`.

## Operar

| Tarefa | Comando na VPS |
|---|---|
| Estado e registros | `systemctl status m3d-os` e `journalctl -u m3d-os -n 100` |
| Backup agora | `m3d-os-backup` (diário às 04:10, 14 cópias em `/opt/os.m3d/backups`) |
| Restringir o console por IP | variável `IP_ADMIN` no GitHub, ou `--ip-admin` no script |
| Versão | `cat /opt/os.m3d/app/VERSION` |

Antes de cada atualização há um backup. Se a versão nova não responder, o script volta ao código anterior e a publicação aparece como falha. O banco não é revertido.

O backup contém a chave do cofre e as configurações: ao copiar para fora da VPS, criptografe.
