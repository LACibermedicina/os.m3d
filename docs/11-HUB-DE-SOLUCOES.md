# Hub de soluções, marketplace e créditos TM3D

O hub é o painel web dos usuários. Cada pessoa entra com a mesma conta das estações, instala soluções pela loja e paga com créditos **TM3D**, que valem em todos os apps. Cada app roda no próprio subdomínio e recebe a identidade, o saldo e os dados do usuário.

TM3D é um crédito pré-pago inteiro, de circuito fechado: não há saque nem transferência entre usuários. Confirme com seu contador e advogado as regras fiscais e de consumo aplicáveis à venda de créditos.

## Colocar no ar

No `plano.json`, seção `servidor.hub`:

| Campo | Uso |
|---|---|
| url | Endereço público do painel, por exemplo `https://hub.seudominio.com` |
| dominio_apps | Domínio pai dos apps. Vazio: usa o próprio host do painel |
| porta, porta_interna | 8090 (painel e apps) e 8091 (API para apps, só em 127.0.0.1) |
| atras_de_proxy | `true` se nginx ou Caddy termina o TLS; o hub passa a ouvir só em 127.0.0.1 |
| certificado, chave | Certificado público curinga, se o hub termina o TLS |
| pagamento | nome, checkout_url e segredo do meio de pagamento |

Com `url` = `https://hub.seudominio.com` e `dominio_apps` = `seudominio.com`, um app de subdomínio `orcador` abre em `https://orcador.seudominio.com`.

1. Crie no DNS os registros de `hub.seudominio.com` e `*.seudominio.com` apontando para o servidor.
2. Emita um certificado que cubra os dois nomes (o curinga exige validação por DNS).
3. Se usar proxy, repasse o cabeçalho `Host` original e `X-Forwarded-For`, e habilite WebSocket.
4. Use um domínio dedicado: os apps dividem o mesmo domínio pai com tudo o que estiver nele.

Para testar em um só computador, deixe `https://m3d.localhost:8090`: o navegador resolve `*.localhost` sozinho. O certificado sai da CA própria, então importe `ca.crt` no navegador.

### Atualizar da 0.5.0

O instalador mestre não substitui uma instalação existente. Faça backup, copie os arquivos de `componentes/` para `<prefixo>/app`, acrescente as variáveis `M3D_HUB_*` e `M3D_VAULT_KEY` ao `m3d.env` e reinicie. As tabelas novas são criadas na partida; usuários, estações e pacotes continuam.

## Importar e publicar uma solução

1. Envie o pacote em **Apps e módulos** ou um web app em **Conversor de web apps**. Todo app com tela vira um rascunho no **Marketplace**.
2. Em **Configurar**, defina subdomínio, cobrança (gratuito, licença única ou mensal), preço e quem vê na loja.
3. Para usuários específicos, use **só os escolhidos** e marque quem vê. Marcar **Instalado** põe o app no painel da pessoa sem cobrar.
4. Mude o estado para **publicado**.

Um app que já roda em outro servidor entra por **Registrar app**: informe a URL de origem e o hub faz a ponte no subdomínio. Restrinja a origem para aceitar só o hub.

### Bloco hub do manifesto (opcional)

```
"hub": { "subdomain": "orcador", "price": 50, "billing": "once", "category": "Produção", "tagline": "Frase curta", "spend_limit": 100 }
```

São sugestões: nada é publicado sem o administrador.

## Integrar um app à carteira

O gateway envia a cada requisição `X-M3D-User`, `X-M3D-App` e `X-M3D-Token` (válido por 15 minutos). Confie na identidade validando o token na API. O app recebe `M3D_HUB_API` e `M3D_APP_KEY` no ambiente; para apps externos, use **Mostrar chave de API**.

| Rota em M3D_HUB_API | Uso |
|---|---|
| GET /app/v1/me | user, balance, spend_limit, spent_30d |
| POST /app/v1/charge | amount (inteiro), memo, key (8 a 80 caracteres; a mesma key nunca cobra duas vezes) |
| GET e PUT /app/v1/data | Dados do usuário neste app: `{"data": {...}}`, até 256 KB |

Cabeçalhos: `Authorization: Bearer M3D_APP_KEY`, `X-M3D-App` e `X-M3D-Token`. Erro 402: sem saldo ou limite atingido; 403: sem licença ou carteira bloqueada.

No navegador, web apps convertidos já têm `m3d.balance()`, `m3d.charge(2, "motivo")`, `m3d.getData()` e `m3d.setData({...})`. Outros apps carregam `<script src="/__m3d/m3d.js"></script>`. Para entregar algo pago, cobre pelo servidor do app, não pelo navegador.

O exemplo completo está em `exemplos/app-com-creditos`.

## Vender créditos

Cadastre os pacotes em **Créditos TM3D**. Sem meio de pagamento configurado, o pedido fica pendente e o administrador confirma quando receber.

### Stripe ou Mercado Pago

Com `STRIPE_SECRET_KEY` ou `MERCADOPAGO_ACCESS_TOKEN` no ambiente, a compra abre o checkout do provedor e credita sozinha. A conta pode ser a mesma do APPet: cada app ignora as vendas do outro. O reembolso é feito no painel do provedor e retira os créditos; reembolso parcial fica registrado na auditoria para ajuste manual. Passo a passo no guia da VPS.

### Outro meio de pagamento

Preencha `checkout_url` e `segredo` (os dois lados usam o mesmo segredo). O hub abre:

```
CHECKOUT_URL?order=ped_...&amount=1990&currency=BRL&description=...&return_url=...&sig=...
```

`amount` está em centavos e `sig` é HMAC-SHA256 (hexadecimal) de `order.amount.currency`. Ao confirmar, o meio de pagamento chama `POST <url do hub>/api/pay/webhook`:

```
X-M3D-Timestamp: 1790000000
X-M3D-Signature: HMAC-SHA256(segredo, timestamp + "." + corpo) em hexadecimal

{"order":"ped_...","status":"paid","amount":1990,"currency":"BRL","payment_id":"id-unico"}
```

Use `"status":"refunded"` para estorno. Avisos repetidos não creditam de novo. Se os créditos estornados já foram gastos, o hub retira o que resta e bloqueia a carteira.

## Segurança da carteira

| Risco | Controle |
|---|---|
| Cobrança dupla ou saldo negativo | Transações exclusivas, chave de idempotência e trava de saldo no banco |
| App que gasta demais | Limite de 30 dias por app, definido pelo usuário |
| Adulteração do extrato | Livro de partidas dobradas encadeado por HMAC; botão **Verificar livro-razão** |
| Um app agir por outro | Sessão por subdomínio e conferência da origem exata |
| Vazamento do banco | Dados dos apps cifrados com AES-256-GCM; senhas nunca gravadas |
| Sessão roubada | Trocar a senha ou sair encerra o painel e todos os apps |

`vault.key` abre os dados e confere o livro. **Faça backup dela junto com `m3d.db`, em local separado**: sem ela, os dados dos apps são perdidos.

## Limites conhecidos

- Apps `process` e `pm2` rodam com o usuário do servidor e podem ler o cofre. Para código de terceiros, use Docker ou um app externo.
- Apps Docker chamam a API pelo endereço público do hub, que precisa de um certificado reconhecido dentro do contêiner.
- Dados locais de um web app na estação e no hub são separados; `m3d.*` só existe no hub.
- Web apps convertidos continuam com um único HTML de até 2 MB. IndexedDB funciona, mas fica no navegador, fora do cofre.
- O hub roda em um único servidor com SQLite.

## Testar

`python3 testes/test_hub.py` sobe um servidor temporário e faz 74 verificações de compra, cobrança, isolamento e auditoria. `testes/test_login_social.py` cobre a entrada com Google, Microsoft, Apple e e-mail.
