"""OS.m3d.pro - Hub de soluções: marketplace, carteira de créditos TM3D, cofre de dados por app e gateway de subdomínios.

Painel do usuário ... M3D_HUB_URL (ex.: https://hub.exemplo.com)       porta local M3D_HUB_PORT (8090)
Apps ................ https://SUBDOMINIO.<M3D_HUB_APPS_DOMAIN>         (padrão: o próprio host do hub)
API para os apps .... http://127.0.0.1:M3D_HUB_API_PORT/app/v1 (8091)  também em M3D_HUB_URL/app/v1

TM3D é um crédito pré-pago inteiro, de circuito fechado (só vale dentro do hub): não há saque nem transferência entre usuários."""
import base64, collections, contextlib, hashlib, hmac, http.client, json, os, re, secrets, select, socket, ssl, sys, threading, time, urllib.error, urllib.request
from urllib.parse import parse_qs, quote, urlencode, urlsplit
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
import m3d_auth as A
import m3d_packages as PK
import m3d_auth_social as SOC

HERE = os.path.dirname(os.path.abspath(__file__)); E = os.environ.get
PORT, API_PORT, BIND = int(E("M3D_HUB_PORT", 8090)), int(E("M3D_HUB_API_PORT", 8091)), E("M3D_HUB_BIND", "0.0.0.0")
PLAIN, TRUST = E("M3D_HUB_PLAIN") == "1", E("M3D_HUB_TRUST_PROXY") == "1"     # atrás de nginx/Caddy
CERT, KEY = E("M3D_HUB_CERT") or E("M3D_CERT"), E("M3D_HUB_KEY") or E("M3D_KEY")
URL = (E("M3D_HUB_URL") or f"{'https' if CERT and KEY and not PLAIN else 'http'}://m3d.localhost:{PORT}").rstrip("/")
_u = urlsplit(URL); HOST, SECURE, PSUF = _u.hostname, _u.scheme == "https", f":{_u.port}" if _u.port else ""
APPS_DOMAIN = (E("M3D_HUB_APPS_DOMAIN") or HOST).lower()
# Compra de créditos: mesmas variáveis do APPet (na VPS, as chaves vêm de /etc/m3d/comum.env)
PAY = {"nome": E("M3D_PAY_NAME", ""), "checkout": E("M3D_PAY_CHECKOUT_URL", ""), "segredo": E("M3D_PAY_SECRET", "")}
STRIPE, STRIPE_WH, MP = E("STRIPE_SECRET_KEY", ""), E("STRIPE_WEBHOOK_SECRET", ""), E("MERCADOPAGO_ACCESS_TOKEN", "")
STRIPE_API, MP_API = E("M3D_STRIPE_API", "https://api.stripe.com"), E("M3D_MP_API", "https://api.mercadopago.com")
PMC = E("STRIPE_PMC_TEST" if re.match(r"(sk|rk)_test_", STRIPE) else "STRIPE_PMC_LIVE", "")
PROVIDER = "externo" if PAY["checkout"] and PAY["segredo"] else "mercadopago" if E("PAYMENT_PROVIDER") == "mercadopago" and MP else "stripe" if E("PAYMENT_PROVIDER", "stripe") == "stripe" and STRIPE else ""
PAY["nome"] = PAY["nome"] or {"stripe": "Stripe", "mercadopago": "Mercado Pago"}.get(PROVIDER, "")
PACKS = (("p1", "100 créditos", 100, 1990), ("p2", "330 créditos (300 + 30 bônus)", 330, 4990), ("p3", "920 créditos (800 + 120 bônus)", 920, 11990))      # tabela do APPet; entram ocultos
SESSION, PERIOD, MAX_DATA, MAX_BODY = 12 * 3600, 30 * 86400, 256 << 10, 200 << 20
BILL, VIS, STAT = ("free", "once", "monthly"), ("public", "restricted"), ("draft", "published", "suspended")
SUB_RE = re.compile(r"^[a-z0-9]([a-z0-9-]{0,30}[a-z0-9])?$"); KEY_RE = re.compile(r"^[A-Za-z0-9._:-]{8,80}$")
RESERVED = {"www", "api", "admin", "hub", "console", "mail", "smtp", "ftp", "ns1", "ns2", "login", "pay", "static"} | ({HOST[:-len(APPS_DOMAIN) - 1]} if HOST.endswith("." + APPS_DOMAIN) else set())
CK_HUB, CK_APP = (("__Host-" if SECURE else "") + n for n in ("m3d_hub", "m3d_app"))
HOP = {"connection", "keep-alive", "proxy-authenticate", "proxy-authorization", "proxy-connection", "te", "trailer", "transfer-encoding", "upgrade"}
PEND, USED, RATE, LOCK = {}, {}, collections.defaultdict(collections.deque), threading.Lock(); _VAULT = None

class Err(Exception):
    def __init__(s, code, msg): super().__init__(msg); s.code = code
def need(ok, msg, code=400):
    if not ok: raise Err(code, msg)
def is_int(v, lo, hi): return isinstance(v, int) and not isinstance(v, bool) and lo <= v <= hi
def origin(sub): return f"{_u.scheme}://{sub}.{APPS_DOMAIN}{PSUF}"

# ---------- cofre: chave própria, independente do M3D_SECRET ----------
def vault(S=None):
    global _VAULT
    if _VAULT: return _VAULT
    if E("M3D_VAULT_HEX"): _VAULT = bytes.fromhex(E("M3D_VAULT_HEX")); assert len(_VAULT) == 32, "M3D_VAULT_HEX inválida"; return _VAULT
    p = E("M3D_VAULT_KEY") or os.path.join(os.path.dirname(os.path.abspath(E("M3D_DB", "m3d.db"))), "vault.key")
    try:
        fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w") as f: f.write(secrets.token_hex(32))
    except FileExistsError: pass
    k = bytes.fromhex(open(p).read().strip())
    if len(k) != 32: raise RuntimeError("vault.key inválida")
    _VAULT = k; return k
def mac(purpose, *parts): return hmac.new(vault(), "\x1f".join([purpose, *map(str, parts)]).encode(), "sha256").hexdigest()
def token(purpose, p):
    b = base64.urlsafe_b64encode(json.dumps(p).encode()).decode(); return b + "." + mac("tok:" + purpose, b)
def untoken(purpose, t):
    try:
        b, s = t.split(".")
        if not hmac.compare_digest(s, mac("tok:" + purpose, b)): return None
        p = json.loads(base64.urlsafe_b64decode(b)); return p if p["exp"] > time.time() else None
    except Exception: return None
def app_key(app): return mac("appkey", app)
def _aes(): return AESGCM(hmac.new(vault(), b"dados", "sha256").digest())
def data_get(c, user, app):
    r = c.execute("SELECT blob FROM hub_data WHERE user=? AND app=?", (user, app)).fetchone()
    return json.loads(_aes().decrypt(r[0][:12], r[0][12:], f"{user}\x1f{app}".encode())) if r else {}
def data_put(c, user, app, slot, value):
    need(isinstance(value, dict), "os dados devem ser um objeto JSON"); need(len(json.dumps(value)) <= MAX_DATA, "dados acima de 256 KB", 413)
    with tx(c):
        d = data_get(c, user, app); d[slot] = value; n = os.urandom(12)
        c.execute("INSERT INTO hub_data VALUES(?,?,?,?) ON CONFLICT(user,app) DO UPDATE SET blob=excluded.blob, ts=excluded.ts",
                  (user, app, n + _aes().encrypt(n, json.dumps(d).encode(), f"{user}\x1f{app}".encode()), time.time()))

# ---------- banco ----------
def init(c):
    novo = not c.execute("SELECT 1 FROM sqlite_master WHERE name='hub_packs'").fetchone()
    c.executescript("""
    CREATE TABLE IF NOT EXISTS hub_apps(id TEXT PRIMARY KEY, subdomain TEXT UNIQUE NOT NULL, price INTEGER DEFAULT 0, billing TEXT DEFAULT 'free', category TEXT DEFAULT '',
        tagline TEXT DEFAULT '', visibility TEXT DEFAULT 'restricted', status TEXT DEFAULT 'draft', upstream TEXT DEFAULT '', spend_default INTEGER DEFAULT 0, own_row INTEGER DEFAULT 0, updated REAL);
    CREATE TABLE IF NOT EXISTS hub_allow(app TEXT, user TEXT, PRIMARY KEY(app,user));
    CREATE TABLE IF NOT EXISTS hub_installs(user TEXT, app TEXT, state TEXT, billing TEXT, price INTEGER, installed REAL, expires REAL, auto_renew INTEGER DEFAULT 1, spend_limit INTEGER DEFAULT 0, PRIMARY KEY(user,app));
    CREATE TABLE IF NOT EXISTS hub_accounts(acct TEXT PRIMARY KEY, balance INTEGER NOT NULL DEFAULT 0, CHECK(balance>=0 OR acct LIKE 'sys:%'));
    CREATE TABLE IF NOT EXISTS hub_wallets(user TEXT PRIMARY KEY, acct TEXT UNIQUE NOT NULL, frozen INTEGER DEFAULT 0);
    CREATE TABLE IF NOT EXISTS hub_ledger(id INTEGER PRIMARY KEY, ts REAL, tx TEXT UNIQUE NOT NULL, debit TEXT, credit TEXT, amount INTEGER NOT NULL CHECK(amount>0), kind TEXT, app TEXT, memo TEXT, hash TEXT);
    CREATE INDEX IF NOT EXISTS hub_ledger_d ON hub_ledger(debit, ts); CREATE INDEX IF NOT EXISTS hub_ledger_c ON hub_ledger(credit, ts);
    CREATE TABLE IF NOT EXISTS hub_packs(id TEXT PRIMARY KEY, name TEXT, credits INTEGER, cents INTEGER, active INTEGER DEFAULT 1);
    CREATE TABLE IF NOT EXISTS hub_orders(id TEXT PRIMARY KEY, user TEXT, acct TEXT, pack TEXT, credits INTEGER, cents INTEGER, currency TEXT, status TEXT, created REAL, paid REAL, via TEXT, payment_id TEXT UNIQUE, session TEXT, url TEXT);
    CREATE TABLE IF NOT EXISTS hub_sessions(sid TEXT PRIMARY KEY, user TEXT, vtag TEXT, exp REAL);
    CREATE TABLE IF NOT EXISTS hub_data(user TEXT, app TEXT, blob BLOB, ts REAL, PRIMARY KEY(user,app));
    CREATE TRIGGER IF NOT EXISTS hub_ledger_nu BEFORE UPDATE ON hub_ledger BEGIN SELECT RAISE(ABORT,'livro imutável'); END;
    CREATE TRIGGER IF NOT EXISTS hub_ledger_nd BEFORE DELETE ON hub_ledger BEGIN SELECT RAISE(ABORT,'livro imutável'); END;""")
    if "session" not in {r[1] for r in c.execute("PRAGMA table_info(hub_orders)")}: c.execute("ALTER TABLE hub_orders ADD COLUMN session TEXT"); c.execute("ALTER TABLE hub_orders ADD COLUMN url TEXT")
    SOC.init(c)
    if novo: c.executemany("INSERT INTO hub_packs VALUES(?,?,?,?,0)", PACKS)
    c.commit()
@contextlib.contextmanager
def tx(c):
    """Transação de escrita exclusiva: lê e grava saldos sem corrida entre requisições."""
    if c.in_transaction: yield; return
    c.execute("BEGIN IMMEDIATE")
    try: yield
    except BaseException: c.rollback(); raise
    else: c.commit()

# ---------- carteira TM3D: livro de partidas dobradas encadeado por HMAC ----------
def wallet(c, user):
    r = c.execute("SELECT * FROM hub_wallets WHERE user=?", (user,)).fetchone()
    if not r:
        with tx(c): c.execute("INSERT OR IGNORE INTO hub_wallets(user,acct) VALUES(?,?)", (user, "usr:" + secrets.token_hex(8)))
        r = c.execute("SELECT * FROM hub_wallets WHERE user=?", (user,)).fetchone()
    return r
def balance(c, acct):
    r = c.execute("SELECT balance FROM hub_accounts WHERE acct=?", (acct,)).fetchone(); return r[0] if r else 0
def _link(prev, r): return mac("ledger", prev, *(r[k] for k in ("id", "ts", "tx", "debit", "credit", "amount", "kind", "app", "memo")))
def post(c, txid, debit, credit, amount, kind, app="", memo=""):
    """Move `amount` de debit para credit. Deve rodar dentro de tx(). Saldo insuficiente aborta tudo."""
    assert c.in_transaction
    if not debit.startswith("sys:"): need(balance(c, debit) >= amount, "saldo TM3D insuficiente", 402)
    for acct, d in ((debit, -amount), (credit, amount)):
        c.execute("INSERT OR IGNORE INTO hub_accounts(acct) VALUES(?)", (acct,)); c.execute("UPDATE hub_accounts SET balance=balance+? WHERE acct=?", (d, acct))
    last = c.execute("SELECT id, hash FROM hub_ledger ORDER BY id DESC LIMIT 1").fetchone()
    r = dict(id=(last["id"] if last else 0) + 1, ts=round(time.time(), 3), tx=txid, debit=debit, credit=credit, amount=amount, kind=kind, app=app, memo=str(memo)[:120])
    c.execute("INSERT INTO hub_ledger VALUES(:id,:ts,:tx,:debit,:credit,:amount,:kind,:app,:memo,:hash)", {**r, "hash": _link(last["hash"] if last else "", r)})
def verify(c):
    prev, n, sums, bad = "", 0, collections.Counter(), None
    for r in c.execute("SELECT * FROM hub_ledger ORDER BY id"):
        n += 1
        if bad is None and (r["id"] != n or not hmac.compare_digest(r["hash"], _link(prev, r))): bad = r["id"]
        prev = r["hash"]; sums[r["debit"]] -= r["amount"]; sums[r["credit"]] += r["amount"]
    acc = {r["acct"]: r["balance"] for r in c.execute("SELECT * FROM hub_accounts")}
    div = sorted(a for a in set(acc) | set(sums) if acc.get(a, 0) != sums.get(a, 0))
    return {"ok": bad is None and not div, "lancamentos": n, "primeiro_invalido": bad, "saldos_divergentes": div, "soma_zero": sum(acc.values()) == 0}
def spent(c, acct, app): return c.execute("SELECT COALESCE(SUM(amount),0) FROM hub_ledger WHERE debit=? AND app=? AND kind='uso' AND ts>?", (acct, app, time.time() - PERIOD)).fetchone()[0]

def charge(c, user, app, b):
    """Cobrança feita por um app. Exige instalação ativa, respeita o limite definido pelo usuário e é idempotente por `key`."""
    amount, key, memo = b.get("amount"), b.get("key"), str(b.get("memo") or "")
    need(is_int(amount, 1, 10**6), "amount deve ser inteiro de 1 a 1000000"); need(isinstance(key, str) and KEY_RE.match(key), "key (idempotência) deve ter de 8 a 80 caracteres")
    with tx(c):
        w = wallet(c, user); txid = f"uso:{app}:{w['acct']}:{key}"; old = c.execute("SELECT amount FROM hub_ledger WHERE tx=?", (txid,)).fetchone()
        if old: need(old[0] == amount, "key já usada com outro valor", 409); return {"ok": True, "repetida": True, "balance": balance(c, w["acct"])}
        a = access(c, user, app); need(a, "app sem licença ativa", 403); need(not w["frozen"], "carteira bloqueada", 403)
        need(spent(c, w["acct"], app) + amount <= a["spend_limit"], "limite mensal deste app atingido (ajuste na carteira)", 402)
        post(c, txid, w["acct"], "app:" + app, amount, "uso", app, memo); return {"ok": True, "repetida": False, "balance": balance(c, w["acct"])}

# ---------- licenças e instalações ----------
def user_apps(c, user):
    r = c.execute("SELECT apps FROM users WHERE name=?", (user,)).fetchone(); return json.loads(r[0]) if r else []
def set_member(c, user, app, on):
    l = [a for a in user_apps(c, user) if a != app] + ([app] if on else []); c.execute("UPDATE users SET apps=? WHERE name=?", (json.dumps(l), user))
def listing(c, app): return c.execute("SELECT h.*, a.name, a.icon, a.description, a.kinds FROM hub_apps h JOIN apps a ON a.id=h.id WHERE h.id=?", (app,)).fetchone()
def access(c, user, app):
    """Fonte única de autorização: usada pelo gateway, pela API dos apps e pela abertura no painel."""
    sync(c, user); l = listing(c, app)
    if not l or l["status"] == "suspended" or app not in user_apps(c, user): return None
    i = c.execute("SELECT * FROM hub_installs WHERE user=? AND app=?", (user, app)).fetchone()
    if i and i["state"] == "suspended": return None
    return dict(i) if i else {"user": user, "app": app, "state": "active", "billing": "grant", "price": 0, "expires": None, "auto_renew": 0, "spend_limit": 0}
def sync(c, user=None):
    """Renova ou suspende assinaturas vencidas."""
    q = "SELECT * FROM hub_installs WHERE state='active' AND expires IS NOT NULL AND expires<?" + (" AND user=?" if user else ""); p = (time.time(),) + ((user,) if user else ())
    if not c.execute(q, p).fetchone(): return
    with tx(c):
        for i in c.execute(q, p).fetchall():
            w = wallet(c, i["user"]); l = c.execute("SELECT status FROM hub_apps WHERE id=?", (i["app"],)).fetchone()
            if i["auto_renew"] and l and l["status"] != "suspended" and not w["frozen"] and balance(c, w["acct"]) >= i["price"]:
                if i["price"]: post(c, f"renova:{w['acct']}:{i['app']}:{i['expires']}", w["acct"], "app:" + i["app"], i["price"], "assinatura", i["app"], "renovação de 30 dias")
                c.execute("UPDATE hub_installs SET expires=? WHERE user=? AND app=?", (time.time() + PERIOD, i["user"], i["app"]))
            else:
                c.execute("UPDATE hub_installs SET state='suspended' WHERE user=? AND app=?", (i["user"], i["app"])); set_member(c, i["user"], i["app"], False)
def visible(c, user, l): return l["status"] == "published" and (l["visibility"] == "public" or c.execute("SELECT 1 FROM hub_allow WHERE app=? AND user=?", (l["id"], user)).fetchone() is not None)
def install(c, user, app, b):
    with tx(c):
        sync(c, user); l = listing(c, app); i = c.execute("SELECT * FROM hub_installs WHERE user=? AND app=?", (user, app)).fetchone(); now = time.time()
        owned = i and i["state"] != "suspended" and (i["expires"] is None or i["expires"] > now)
        need(l and l["status"] != "suspended" and (visible(c, user, l) or owned), "app não disponível para você", 404); need(target(c, l), "app ainda não executável no servidor", 409)
        if app in user_apps(c, user) and (not i or owned): return {"ok": True, "cobrado": 0}
        lim = b.get("spend_limit", l["spend_default"]); need(is_int(lim, 0, 10**6), "limite mensal inválido"); cost = 0
        if owned: c.execute("UPDATE hub_installs SET state='active', auto_renew=?, spend_limit=? WHERE user=? AND app=?", (int(i["billing"] == "monthly"), lim, user, app))
        else:
            cost = 0 if l["billing"] == "free" else l["price"]; need(b.get("price") == cost, "o preço mudou; atualize a loja e confirme de novo", 409)
            if cost:
                w = wallet(c, user); need(not w["frozen"], "carteira bloqueada", 403)
                post(c, f"instala:{w['acct']}:{app}:{secrets.token_hex(6)}", w["acct"], "app:" + app, cost, "assinatura" if l["billing"] == "monthly" else "licença", app, "instalação de " + l["name"])
            c.execute("INSERT OR REPLACE INTO hub_installs VALUES(?,?,?,?,?,?,?,?,?)", (user, app, "active", l["billing"], cost, now, now + PERIOD if l["billing"] == "monthly" else None, int(l["billing"] == "monthly"), lim))
        set_member(c, user, app, True); return {"ok": True, "cobrado": cost}
def uninstall(c, user, app):
    """Remove do painel e das estações. A licença paga continua válida (até vencer) e os dados ficam no cofre."""
    with tx(c): c.execute("UPDATE hub_installs SET state='removed', auto_renew=0 WHERE user=? AND app=? AND state='active'", (user, app)); set_member(c, user, app, False)
def grant(c, user, app, on):
    with tx(c):
        need(c.execute("SELECT 1 FROM users WHERE name=?", (user,)).fetchone(), "usuário não encontrado", 404)
        if not on: c.execute("UPDATE hub_installs SET state='removed', auto_renew=0 WHERE user=? AND app=?", (user, app)); set_member(c, user, app, False); return
        l = listing(c, app); need(l, "app não encontrado", 404); sync(c, user)
        i = c.execute("SELECT * FROM hub_installs WHERE user=? AND app=?", (user, app)).fetchone()
        if i and i["state"] == "removed" and (i["expires"] is None or i["expires"] > time.time()): c.execute("UPDATE hub_installs SET state='active' WHERE user=? AND app=?", (user, app))
        elif not access(c, user, app): c.execute("INSERT OR REPLACE INTO hub_installs VALUES(?,?,'active','grant',0,?,NULL,0,?)", (user, app, time.time(), l["spend_default"]))
        set_member(c, user, app, True)

# ---------- destino de cada app ----------
def target(c, l):
    """('url', http://...) para serviço ou app externo; ('web',) para HTML único; None se o app não tem como abrir."""
    if l["upstream"]: return ("url", l["upstream"])
    r = c.execute("SELECT type, manifest FROM packages WHERE id=?", (l["id"],)).fetchone()
    return _target(json.loads(r["manifest"])) if r else None
def _target(m):
    if m["type"] == "client": return ("web",) if m.get("web") else None
    if m["type"] != "service": return None
    p = (m.get("process") or m.get("pm2") or {}).get("port") or next((x.split(":")[0] for x in (m.get("docker") or {}).get("ports", [])), None)
    return ("url", f"http://127.0.0.1:{p}") if p else None
def free_sub(c, want, app):
    n, s = 1, want
    while s in RESERVED or not SUB_RE.match(s) or c.execute("SELECT 1 FROM hub_apps WHERE subdomain=? AND id<>?", (s, app)).fetchone(): n += 1; s = f"{want[:26].strip('-') or 'app'}-{n}"
    return s
def ensure_row(c, app, name, icon, desc):
    return c.execute("INSERT OR IGNORE INTO apps VALUES(?,?,?,?,?)", (app, name, icon or "🧩", json.dumps(["desktop", "phone"]), desc or "")).rowcount
def on_package(c, m):
    """Todo pacote com tela vira um rascunho no marketplace, com as sugestões do bloco `hub` do manifesto."""
    if not _target(m): return
    h, i = m.get("hub") or {}, m["id"]; own = ensure_row(c, i, m["name"], m.get("icon"), m.get("description"))
    if c.execute("SELECT 1 FROM hub_apps WHERE id=?", (i,)).fetchone():
        if own: c.execute("UPDATE hub_apps SET own_row=1 WHERE id=?", (i,))
        return
    b = h.get("billing", "free")
    c.execute("INSERT INTO hub_apps VALUES(?,?,?,?,?,?,'restricted','draft','',?,?,?)", (i, free_sub(c, h.get("subdomain") or i, i), h.get("price", 0) if b != "free" else 0, b, h.get("category", ""), h.get("tagline", ""), h.get("spend_limit", 0), own, time.time()))
def on_package_removed(c, i):
    r = c.execute("SELECT own_row FROM hub_apps WHERE id=?", (i,)).fetchone()
    if r: c.execute("UPDATE hub_apps SET status='draft', own_row=0 WHERE id=?", (i,))
    if r and r[0]: c.execute("DELETE FROM apps WHERE id=?", (i,))
def env_for(app, docker=False): return {"M3D_HUB_API": URL if docker else f"http://127.0.0.1:{API_PORT}", "M3D_APP_KEY": app_key(app), "M3D_APP_URL_HUB": URL}
def station_url(c, app): l = listing(c, app); return f"{URL}/go/{app}" if l and l["status"] != "suspended" and target(c, l) else None
def station_ok(c, user, app): return c.execute("SELECT 1 FROM hub_apps WHERE id=?", (app,)).fetchone() is None or access(c, user, app) is not None
def user_deleted(c, user):
    """A conta contábil fica no livro, mas sem dono: um futuro usuário homônimo não herda nada."""
    w = c.execute("SELECT acct FROM hub_wallets WHERE user=?", (user,)).fetchone(); left = balance(c, w[0]) if w else 0
    for t in ("wallets", "installs", "allow", "sessions", "data", "identities", "emails"): c.execute(f"DELETE FROM hub_{t} WHERE user=?", (user,))
    c.commit(); return left

# ---------- compra de créditos ----------
def new_order(c, user, pack):
    p = c.execute("SELECT * FROM hub_packs WHERE id=? AND active=1", (str(pack),)).fetchone(); need(p, "pacote de créditos indisponível", 404); w = wallet(c, user)
    need(c.execute("SELECT COUNT(*) FROM hub_orders WHERE acct=? AND status='pendente' AND created>?", (w["acct"], time.time() - 86400)).fetchone()[0] < 10, "muitos pedidos pendentes; conclua ou aguarde", 429)
    i = "ped_" + secrets.token_hex(10); c.execute("INSERT INTO hub_orders(id,user,acct,pack,credits,cents,currency,status,created,via) VALUES(?,?,?,?,?,?,'BRL','pendente',?,'')", (i, user, w["acct"], p["id"], p["credits"], p["cents"], time.time())); c.commit()
    if PROVIDER in ("stripe", "mercadopago"):
        try: sid, url = (stripe_session if PROVIDER == "stripe" else mp_preference)(i, user, p)
        except PayErr as e:
            c.execute("UPDATE hub_orders SET status='cancelado' WHERE id=?", (i,)); c.commit(); print("pagamento:", e, file=sys.stderr); raise Err(502, "o pagamento está indisponível agora; tente de novo em instantes")
        c.execute("UPDATE hub_orders SET session=?, url=?, via=? WHERE id=?", (sid, url, PAY["nome"], i)); c.commit(); return {"order": i, "checkout": url}
    return {"order": i, "checkout": checkout(i, p["cents"], p["name"])}
class PayErr(Exception): pass
def call(base, path, key, form=None, body=None):
    data = urlencode(form).encode() if form is not None else json.dumps(body).encode() if body is not None else None
    r = urllib.request.Request(base + path, data=data, headers={"Authorization": "Bearer " + key, "Content-Type": "application/x-www-form-urlencoded" if form is not None else "application/json", **({"Stripe-Version": "2026-03-25.dahlia"} if base == STRIPE_API else {})})
    try:
        with urllib.request.urlopen(r, timeout=20) as x: return json.load(x)
    except urllib.error.HTTPError as e:
        try: m = json.load(e); m = m.get("error") if isinstance(m.get("error"), dict) else m
        except Exception: m = {}
        x = PayErr(f"HTTP {e.code} {str(m.get('message', ''))[:200]}"); x.param = m.get("param"); raise x
    except (OSError, ValueError) as e: raise PayErr(type(e).__name__)
def stripe_session(i, user, p):
    f = {"mode": "payment", "line_items[0][quantity]": 1, "line_items[0][price_data][currency]": "brl", "line_items[0][price_data][unit_amount]": p["cents"], "line_items[0][price_data][product_data][name]": f"OS.m3d.pro · {p['credits']} TM3D",
         "success_url": f"{URL}/?pedido={i}", "cancel_url": f"{URL}/?pedido={i}", "client_reference_id": i, "metadata[app]": "os.m3d", "metadata[orderId]": i, "expires_at": int(time.time()) + 23 * 3600}
    try: s = call(STRIPE_API, "/v1/checkout/sessions", STRIPE, {**f, "payment_method_configuration": PMC} if PMC else f)
    except PayErr as e:
        if not (PMC and getattr(e, "param", None) == "payment_method_configuration"): raise
        s = call(STRIPE_API, "/v1/checkout/sessions", STRIPE, f)      # pmc_ de outra conta ou modo: usa os métodos padrão, como o APPet
    return s["id"], s["url"]
def mp_preference(i, user, p):
    b = f"{URL}/?pedido={i}"; d = call(MP_API, "/checkout/preferences", MP, body={"items": [{"title": f"OS.m3d.pro · {p['credits']} TM3D", "quantity": 1, "unit_price": p["cents"] / 100, "currency_id": "BRL"}], "external_reference": i, "metadata": {"app": "os.m3d"}, "back_urls": {"success": b, "failure": b, "pending": b}, "auto_return": "approved", "notification_url": URL + "/api/pay/webhook/mercadopago"})
    return d["id"], d["init_point"]
def settle_stripe(S, c, s):
    """Credita a partir de uma Checkout Session já autenticada (webhook assinado ou consulta direta ao Stripe)."""
    o = c.execute("SELECT * FROM hub_orders WHERE id=?", (str(s.get("client_reference_id")),)).fetchone()
    if not o or s.get("id") != o["session"]: return False            # pedido de outro app da mesma conta Stripe
    if s.get("payment_status") == "paid":
        if s.get("amount_total") != o["cents"] or s.get("currency") != "brl": S.log(c, "hub_pay_mismatch", o["user"], "", o["id"]); return False
        return credit(S, c, o, s.get("payment_intent") or s["id"])
    if s.get("status") == "expired": c.execute("UPDATE hub_orders SET status='cancelado' WHERE id=? AND status='pendente'", (o["id"],)); c.commit()
    return False
def credit(S, c, o, pid):
    if o["status"] != "pendente" and o["status"] != "cancelado": return False
    if o["status"] == "cancelado": c.execute("UPDATE hub_orders SET status='pendente' WHERE id=?", (o["id"],)); c.commit()      # pago depois de cancelado: o dinheiro entrou, o crédito é devido
    if pay_order(c, o["id"], PAY["nome"], pid): S.log(c, "hub_credit", o["user"], "", f"{o['id']} +{o['credits']} TM3D via {PAY['nome']}"); return True
    return False
def check_order(S, c, o):
    if PROVIDER == "stripe" and o["status"] == "pendente" and o["session"]:
        try: settle_stripe(S, c, call(STRIPE_API, "/v1/checkout/sessions/" + quote(o["session"], safe=""), STRIPE))
        except PayErr as e: print("stripe:", e, file=sys.stderr)
def stripe_webhook(S, c, h):
    need(STRIPE_WH, "webhook do Stripe não configurado", 404); raw = h.raw(1 << 20); kv = [x.split("=", 1) for x in h.headers.get("Stripe-Signature", "").split(",") if "=" in x]; ts = dict(kv).get("t", "")
    good = hmac.new(STRIPE_WH.encode(), ts.encode() + b"." + raw, "sha256").hexdigest()
    need(ts.isdigit() and abs(time.time() - int(ts)) <= 300 and any(k == "v1" and hmac.compare_digest(v.encode(), good.encode()) for k, v in kv), "assinatura inválida", 401)
    try: ev = json.loads(raw); t, ob = ev["type"], ev["data"]["object"]
    except Exception: raise Err(400, "corpo inválido")
    if t in ("checkout.session.completed", "checkout.session.async_payment_succeeded", "checkout.session.expired"): settle_stripe(S, c, ob)
    elif t == "charge.refunded" and ob.get("refunded") or t == "charge.dispute.funds_withdrawn": refund_by_payment(S, c, ob.get("payment_intent"))
    elif t == "charge.refunded": S.log(c, "hub_refund_partial", "", "", f"{ob.get('payment_intent')}: ajuste os créditos à mão") if c.execute("SELECT 1 FROM hub_orders WHERE payment_id=?", (str(ob.get("payment_intent")),)).fetchone() else None
    return {"received": True}
def mp_webhook(S, c, h):
    need(PROVIDER == "mercadopago", "Mercado Pago não configurado", 404)
    try: b = json.loads(h.raw(65536) or b"{}")
    except ValueError: b = {}
    pid = str(((b.get("data") or {}) if isinstance(b, dict) else {}).get("id") or h.q.get("data.id") or ""); need(pid.isdigit(), "pagamento inválido")
    try: p = call(MP_API, "/v1/payments/" + pid, MP)                 # a notificação não é confiável: vale o que a API responde
    except PayErr: return {"ok": True}
    o = c.execute("SELECT * FROM hub_orders WHERE id=?", (str(p.get("external_reference")),)).fetchone()
    if o and p.get("status") == "approved":
        if round(float(p.get("transaction_amount") or 0) * 100) == o["cents"] and p.get("currency_id") == "BRL": credit(S, c, o, "mp:" + pid)
        else: S.log(c, "hub_pay_mismatch", o["user"], "", o["id"])
    elif o and p.get("status") in ("refunded", "charged_back"): refund_by_payment(S, c, "mp:" + pid)
    return {"ok": True}
def refund_by_payment(S, c, pid):
    o = c.execute("SELECT * FROM hub_orders WHERE payment_id=? AND status='pago'", (str(pid),)).fetchone()
    if o and refund_order(c, o["id"]): S.log(c, "hub_refund", o["user"], "", o["id"])
def checkout(i, cents, desc):
    if PROVIDER != "externo": return None
    q = {"order": i, "amount": cents, "currency": "BRL", "description": desc, "return_url": URL + "/?pedido=" + i}
    q["sig"] = hmac.new(PAY["segredo"].encode(), f"{i}.{cents}.BRL".encode(), "sha256").hexdigest()
    return PAY["checkout"] + ("&" if "?" in PAY["checkout"] else "?") + urlencode(q)
def pay_order(c, i, via, payment_id):
    with tx(c):
        o = c.execute("SELECT * FROM hub_orders WHERE id=?", (i,)).fetchone(); need(o, "pedido não encontrado", 404)
        if o["status"] == "pago": return False
        need(o["status"] == "pendente", "pedido " + o["status"], 409); need(not c.execute("SELECT 1 FROM hub_orders WHERE payment_id=?", (payment_id,)).fetchone(), "pagamento já usado em outro pedido", 409)
        c.execute("UPDATE hub_orders SET status='pago', paid=?, via=?, payment_id=? WHERE id=?", (time.time(), via, payment_id, i))
        post(c, "compra:" + i, "sys:emissao", o["acct"], o["credits"], "compra", "", f"pedido {i}"); return True
def refund_order(c, i):
    with tx(c):
        o = c.execute("SELECT * FROM hub_orders WHERE id=?", (i,)).fetchone(); need(o, "pedido não encontrado", 404)
        if o["status"] == "estornado": return False
        need(o["status"] == "pago", "pedido não está pago", 409); back = min(balance(c, o["acct"]), o["credits"])
        if back: post(c, "estorno:" + i, o["acct"], "sys:emissao", back, "estorno", "", f"pedido {i}")
        if back < o["credits"]: c.execute("UPDATE hub_wallets SET frozen=1 WHERE acct=?", (o["acct"],))   # créditos já gastos: bloqueia até o admin resolver
        c.execute("UPDATE hub_orders SET status='estornado' WHERE id=?", (i,)); return True
def webhook(S, c, h):
    need(PROVIDER == "externo", "pagamento externo não configurado", 404); raw = h.raw(65536); ts = h.headers.get("X-M3D-Timestamp", "")
    need(ts.isdigit() and abs(time.time() - int(ts)) <= 300 and hmac.compare_digest(h.headers.get("X-M3D-Signature", "").encode(), hmac.new(PAY["segredo"].encode(), ts.encode() + b"." + raw, "sha256").hexdigest().encode()), "assinatura inválida", 401)
    try: b = json.loads(raw); i, st = str(b["order"]), b["status"]
    except Exception: raise Err(400, "corpo inválido")
    if st == "paid":
        o = c.execute("SELECT * FROM hub_orders WHERE id=?", (i,)).fetchone(); need(o, "pedido não encontrado", 404)
        need(b.get("amount") == o["cents"] and b.get("currency") == o["currency"], "valor não confere com o pedido", 409); need(isinstance(b.get("payment_id"), str) and b["payment_id"], "payment_id obrigatório")
        if pay_order(c, i, PAY["nome"], b["payment_id"][:100]): S.log(c, "hub_credit", o["user"], "", f"{i} +{o['credits']} TM3D via {PAY['nome']}")
    elif st == "refunded":
        if refund_order(c, i): S.log(c, "hub_refund", "", "", i)
    else: raise Err(400, "status deve ser paid ou refunded")
    return {"ok": True}

# ---------- sessões ----------
def vtag(c, user):
    r = c.execute("SELECT v FROM users WHERE name=?", (user,)).fetchone(); return mac("vtag", r[0]) if r else None      # trocar a senha derruba as sessões
def session(c, h):
    """sid é guardado só como hash; o cookie leva o valor original."""
    raw = h.cookies().get(CK_HUB); return valid_sid(c, hashlib.sha256(raw.encode()).hexdigest()) if raw else None
def valid_sid(c, sid):
    r = c.execute("SELECT * FROM hub_sessions WHERE sid=? AND exp>?", (sid, time.time())).fetchone()
    return r if r and hmac.compare_digest(r["vtag"], vtag(c, r["user"]) or "") else None
def new_session(c, user):
    raw = secrets.token_urlsafe(32); c.execute("DELETE FROM hub_sessions WHERE exp<?", (time.time(),))
    c.execute("INSERT INTO hub_sessions VALUES(?,?,?,?)", (hashlib.sha256(raw.encode()).hexdigest(), user, vtag(c, user), time.time() + SESSION)); c.commit(); return raw
def sso_url(c, s, app, path="/"):
    l = listing(c, app); need(l and access(c, s["user"], app), "app não instalado ou suspenso", 403); need(target(c, l), "app ainda não executável no servidor", 409)
    return origin(l["subdomain"]) + "/__m3d/sso?" + urlencode({"t": token("sso", {"sid": s["sid"], "u": s["user"], "app": app, "j": secrets.token_hex(8), "exp": time.time() + 30}), "p": path})
def safe_path(p): return quote(p, safe="/?&=%#:+,;@!$'()*~-._") if p.startswith("/") and not p.startswith(("//", "/\\")) else "/"
def limited(key, n, per=60):
    now = time.time()
    with LOCK:
        if len(RATE) > 5000: RATE.clear()
        q = RATE[key]
        while q and q[0] < now - per: q.popleft()
        q.append(now); return len(q) > n

SDK = r"""(function(){var f=function(p,m,b){return fetch("/__m3d/api/"+p,{method:m||"GET",headers:{"Content-Type":"application/json"},body:b?JSON.stringify(b):undefined,keepalive:!!(b&&JSON.stringify(b).length<60000)}).then(function(r){return r.json().then(function(j){if(!r.ok){var e=new Error(j.error||"erro");e.status=r.status;throw e}return j})})};
var id=function(){var a=new Uint8Array(12);crypto.getRandomValues(a);return Array.from(a,function(x){return x.toString(16).padStart(2,"0")}).join("")};
window.m3d=Object.assign(window.m3d||{},{me:function(){return f("me")},balance:function(){return f("me").then(function(j){return j.balance})},charge:function(n,memo,key){return f("charge","POST",{amount:n,memo:memo||"",key:key||id()}).then(function(j){try{parent.postMessage({m3d:1,type:"balance"},"*")}catch(e){}return j})},getData:function(){return f("data").then(function(j){return j.data})},setData:function(d){return f("data","PUT",{data:d})}})})();"""
BRIDGE = r"""(function(){var M=%s,S=M.store,t=0,f=function(){t=0;fetch("/__m3d/api/store",{method:"PUT",headers:{"Content-Type":"application/json"},body:JSON.stringify({data:S}),keepalive:JSON.stringify(S).length<60000})},p=function(){if(!t)t=setTimeout(f,300)};addEventListener("pagehide",function(){if(t){clearTimeout(t);f()}});
var L={getItem:function(k){return Object.prototype.hasOwnProperty.call(S,k)?S[k]:null},setItem:function(k,v){S[k]=String(v);p()},removeItem:function(k){delete S[k];p()},clear:function(){for(var k in S)delete S[k];p()},key:function(i){return Object.keys(S)[i]||null},get length(){return Object.keys(S).length}};
Object.defineProperty(window,"localStorage",{value:L,configurable:true});window.m3d={user:M.user,kind:"desktop",id:M.id,mode:"online"}})();"""
MSG = '<!doctype html><html lang="pt-BR"><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>OS.m3d.pro</title><body style="font:16px/1.5 system-ui;text-align:center;padding:12vh 16px;background:#dff3ff;color:#1b1f4b"><h1 style="font-size:22px">%s</h1><p><a target="_top" href="%s">%s</a></p>'

# ---------- servidor HTTP ----------
def make_handler(S, internal):
    class Hub(S.H):
        server_version = "m3d"; sys_version = ""; timeout = 30
        def do_HEAD(self): self.route("HEAD")
        def do_DELETE(self): self.route("DELETE")
        def do_PATCH(self): self.route("PATCH")
        def do_OPTIONS(self): self.route("OPTIONS")
        def out(self, code, body=b"", ctype="application/json; charset=utf-8", headers=()):
            if not isinstance(body, bytes): body = json.dumps(body, ensure_ascii=False).encode() if not isinstance(body, str) else body.encode()
            self._st = code; self.send_response(code)
            hs = {"Content-Type": ctype, "Content-Length": len(body), "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff", "Referrer-Policy": "same-origin", "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; frame-ancestors 'self' " + URL}
            if SECURE: hs["Strict-Transport-Security"] = "max-age=31536000"
            hs.update(headers)
            for k, v in hs.items():
                for x in (v if isinstance(v, list) else [v]): self.send_header(k, str(x))
            self.end_headers(); self.command == "HEAD" or self.wfile.write(body)
        def redirect(self, to, headers=()): self.out(302, b"", "text/plain", {"Location": to, **dict(headers)})
        def cookies(self):
            d = {}
            for p in "; ".join(self.headers.get_all("Cookie") or []).split(";"):
                k, _, v = p.strip().partition("=")
                if k and k not in d: d[k] = v
            return d
        def cookie(self, name, val, age): return f"{name}={val}; Path=/; HttpOnly; SameSite=Lax; Max-Age={age}" + ("; Secure" if SECURE else "")
        def raw(self, mx):
            n = int(self.headers.get("Content-Length") or 0); need(0 <= n <= mx, "corpo grande demais", 413); return self.rfile.read(n)
        def js(self, mx=MAX_DATA * 2):
            try: b = json.loads(self.raw(mx) or b"{}")
            except ValueError: raise Err(400, "JSON inválido")
            need(isinstance(b, dict), "JSON inválido"); return b
        def ip(self): return (self.headers.get("X-Forwarded-For", "").split(",")[-1].strip() if TRUST else "") or self.client_address[0]
        def same_origin(self, o):
            """Apps e painel são o mesmo *site* para o navegador: SameSite não basta, é preciso conferir a origem exata."""
            got = self.headers.get("Origin"); need(got == o if got else self.headers.get("Sec-Fetch-Site") in (None, "same-origin", "none"), "origem não permitida", 403)
        def _route(self, m):
            u = urlsplit(self.path); self.q = {k: v[0] for k, v in parse_qs(u.query).items()}; self.sent = False; c = S.db()
            try:
                if internal or u.path.startswith("/app/v1/") and self.host() == HOST: return self.app_api(c, m, u.path[len("/app/v1/"):]) if u.path.startswith("/app/v1/") else self.out(404, {"error": "não encontrado"})
                if self.host() == HOST: return self.hub(c, m, u.path.rstrip("/") or "/")
                sub = self.host()[:-len(APPS_DOMAIN) - 1] if self.host().endswith("." + APPS_DOMAIN) else None
                l = c.execute("SELECT id FROM hub_apps WHERE subdomain=?", (sub,)).fetchone() if sub else None
                if l: return self.gateway(c, m, u, listing(c, l[0]))
                return self.redirect(URL + "/") if m == "GET" and not sub else self.out(404, MSG % ("Este endereço não tem um app publicado.", URL, "Ir para o painel"), "text/html; charset=utf-8")
            except Err as e: self.sent or self.out(e.code, {"error": str(e)})
            except (BrokenPipeError, ConnectionResetError, TimeoutError): self.close_connection = True
            except Exception as e:
                print("hub:", type(e).__name__, e, file=sys.stderr); self.close_connection = True; self.sent or self.out(500, {"error": "erro interno"})
            finally: c.close()
        def host(self): return (self.headers.get("Host") or "").lower().rsplit(":", 1)[0] if ":" in (self.headers.get("Host") or "") else (self.headers.get("Host") or "").lower()

        # ----- painel -----
        def hub(self, c, m, p):
            P = p.strip("/").split("/")
            if m in ("GET", "HEAD") and p == "/":
                return self.out(200, open(os.path.join(HERE, "hub.html"), "rb").read(), "text/html; charset=utf-8", {"Content-Security-Policy": f"default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data:; connect-src 'self'; frame-src {_u.scheme}://*.{APPS_DOMAIN}{PSUF}; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"})
            if m == "GET" and p == "/health": return self.out(200, {"ok": True})
            if m == "GET" and P[0] == "go" and len(P) == 2:
                s = session(c, self); path = safe_path(self.q.get("p", "/"))
                if s and access(c, s["user"], P[1]): return self.redirect(sso_url(c, s, P[1], path))
                return self.redirect(URL + "/?" + urlencode({"open": P[1]}))
            if P[0] == "auth" and len(P) == 3 and P[2] in ("start", "callback") and m in ("GET", "POST"): return self.social(c, m, P[1], P[2])
            if m == "GET" and p == "/api/auth/config": return self.out(200, SOC.config())
            if m == "POST" and P[:3] == ["api", "pay", "webhook"]:
                fn = {"": webhook, "stripe": stripe_webhook, "mercadopago": mp_webhook}.get("/".join(P[3:])); need(fn, "não encontrado", 404)
                need(not limited("wh:" + self.ip(), 600), "muitas requisições", 429); return self.out(200, fn(S, c, self))
            need(P[0] == "api", "não encontrado", 404)
            if m != "GET": self.same_origin(f"{_u.scheme}://{HOST}{PSUF}"); need("application/json" in self.headers.get("Content-Type", ""), "envie application/json", 415)
            if m == "POST" and p in ("/api/login/start", "/api/login/finish"): need(not limited("lg:" + self.ip(), 30), "muitas tentativas; aguarde um minuto", 429); return (self.login_start if p.endswith("start") else self.login_finish)(c, self.js(8192))
            if m == "POST" and p == "/api/login/email":
                need(not limited("em:" + self.ip(), 20), "muitas tentativas; aguarde um minuto", 429)
                if not SOC.config()["email_link"]: return self.out(200, {"modo": "senha"})
                SOC.send_link(HMOD, c, str(self.js(4096).get("email", "")), URL, self.ip()); return self.out(200, {"modo": "link"})
            if m == "POST" and p == "/api/login/email/finish":
                need(not limited("lg:" + self.ip(), 30), "muitas tentativas; aguarde um minuto", 429); u, novo = SOC.finish_link(HMOD, S, c, self.js(4096).get("t", ""))
                S.log(c, "hub_login", u, "hub", "link por e-mail"); return self.out(200, {"ok": True, "novo": novo}, headers={"Set-Cookie": self.cookie(CK_HUB, new_session(c, u), SESSION)})
            s = session(c, self); need(s, "entre para continuar", 401); user = s["user"]
            if m == "POST" and p == "/api/logout": c.execute("DELETE FROM hub_sessions WHERE sid=?", (s["sid"],)); c.commit(); return self.out(200, {"ok": True}, headers={"Set-Cookie": self.cookie(CK_HUB, "", 0)})
            if m == "GET" and p == "/api/me": return self.out(200, me(c, user) | {"identities": [r[0] for r in c.execute("SELECT provider FROM hub_identities WHERE user=?", (user,))], "emails": [r[0] for r in c.execute("SELECT email FROM hub_emails WHERE user=?", (user,))], "auth": SOC.config()})
            if m == "POST" and p == "/api/password":
                b = self.js(8192); salt, v = str(b.get("salt", "")), str(b.get("v", ""))
                need(re.fullmatch(r"[0-9a-f]{32}", salt) and re.fullmatch(r"[0-9a-f]{64,520}", v) and int(v, 16) > 1, "dados inválidos")
                with tx(c):
                    c.execute("UPDATE users SET salt=?, v=? WHERE name=?", (salt, v, user)); c.execute("DELETE FROM hub_sessions WHERE user=? AND sid<>?", (user, s["sid"])); c.execute("UPDATE hub_sessions SET vtag=? WHERE sid=?", (vtag(c, user), s["sid"]))
                S.log(c, "password_set", user, "hub", "pelo painel"); return self.out(200, {"ok": True})
            if m == "GET" and p == "/api/export": return self.out(200, export(c, user), headers={"Content-Disposition": 'attachment; filename="m3d-meus-dados.json"'})
            if m == "POST" and p == "/api/orders":
                o = new_order(c, user, self.js().get("pack")); S.log(c, "hub_order", user, "", o["order"]); return self.out(200, o)
            if m == "POST" and P[1] == "orders" and len(P) == 4 and P[3] == "check":
                q = lambda: c.execute("SELECT * FROM hub_orders WHERE id=? AND acct=?", (P[2], wallet(c, user)["acct"])).fetchone(); o = q(); need(o, "pedido não encontrado", 404); need(not limited("ck:" + user, 40), "aguarde um instante", 429); check_order(S, c, o); return self.out(200, {"status": q()["status"]})
            if m == "POST" and P[1] == "data" and len(P) == 4 and P[3] == "delete": c.execute("DELETE FROM hub_data WHERE user=? AND app=?", (user, P[2])); c.commit(); S.log(c, "hub_data_deleted", user, "", P[2]); return self.out(200, {"ok": True})
            if m == "POST" and P[1] == "apps" and len(P) == 4:
                app, b = P[2], self.js()
                if P[3] == "open": return self.out(200, {"url": sso_url(c, s, app)})
                if P[3] == "install": r = install(c, user, app, b); S.log(c, "hub_install", user, "", f"{app} {r['cobrado']} TM3D"); return self.out(200, r)
                if P[3] == "uninstall": uninstall(c, user, app); S.log(c, "hub_uninstall", user, "", app); return self.out(200, {"ok": True})
                if P[3] == "settings":
                    a = access(c, user, app); need(a, "app não instalado", 404); lim, ar = b.get("spend_limit", a["spend_limit"]), b.get("auto_renew", bool(a["auto_renew"])); need(is_int(lim, 0, 10**6) and isinstance(ar, bool), "valores inválidos")
                    with tx(c):
                        c.execute("INSERT OR IGNORE INTO hub_installs VALUES(?,?,'active','grant',0,?,NULL,0,0)", (user, app, time.time()))
                        c.execute("UPDATE hub_installs SET spend_limit=?, auto_renew=CASE WHEN billing='monthly' THEN ? ELSE 0 END WHERE user=? AND app=?", (lim, int(ar), user, app))
                    return self.out(200, {"ok": True})
            raise Err(404, "não encontrado")
        def login_start(self, c, b):
            user = b.get("user"); need(isinstance(user, str) and 0 < len(user) <= 64, "usuário inválido")
            try: Ax = int(b["A"], 16)
            except Exception: raise Err(400, "requisição inválida")
            if S.nfails(c, "login_fail", user) >= S.cfg(c, "max_fails"): S.log(c, "lockout", user, "hub", "excesso de falhas"); raise Err(429, "conta bloqueada temporariamente")
            if "@" in user: e_ = c.execute("SELECT user FROM hub_emails WHERE email=?", (user.lower().strip(),)).fetchone(); user = e_[0] if e_ else user
            u = c.execute("SELECT * FROM users WHERE name=?", (user,)).fetchone(); salt = bytes.fromhex(u["salt"]) if u else hmac.new(S.SECRET.encode(), user.encode(), "sha256").digest()[:16]
            srv = A.Server(user, salt, int(u["v"], 16) if u else secrets.randbelow(A.N)); sid = secrets.token_urlsafe(16)
            with LOCK:
                for k in [k for k, x in PEND.items() if x["exp"] < time.time()]: del PEND[k]
                need(len(PEND) < 2000, "servidor ocupado", 503); PEND[sid] = dict(srv=srv, A=Ax, user=user, known=bool(u), exp=time.time() + 30)
            self.out(200, {"sid": sid, "salt": salt.hex(), "B": format(srv.B, "x"), "user": user})
        def login_finish(self, c, b):
            with LOCK: p = PEND.pop(str(b.get("sid")), None)
            need(p and p["exp"] > time.time(), "sessão expirada; tente de novo", 401)
            try: M2 = p["srv"].verify(p["A"], bytes.fromhex(b.get("M1", "")))
            except Exception: M2 = None
            if not M2 or not p["known"]: S.log(c, "login_fail", p["user"], "hub", "prova SRP inválida"); raise Err(401, "usuário ou senha incorretos")
            raw = new_session(c, p["user"]); S.log(c, "hub_login", p["user"], "hub", "ok")
            self.out(200, {"M2": M2.hex()}, headers={"Set-Cookie": self.cookie(CK_HUB, raw, SESSION)})
        def social(self, c, m, prov, step):
            ck = "m3d_oa"; home = URL + "/"
            if step == "start":
                mode = "link" if self.q.get("mode") == "link" else "login"; s = session(c, self) if mode == "link" else None
                if mode == "link" and not s: return self.redirect(home + "?erro=sessao_expirada")
                if not SOC.ready(prov): return self.redirect(home + "?erro=provedor")
                to, br = SOC.start(HMOD, c, prov, mode, s["user"] if s else "", URL)
                return self.redirect(to, {"Set-Cookie": f"{ck}={br}; Path=/auth; HttpOnly; Max-Age=600; " + ("SameSite=None; Secure" if SECURE else "SameSite=Lax")})
            q = dict(self.q)
            if m == "POST": q.update({k: v[0] for k, v in parse_qs(self.raw(65536).decode("utf-8", "replace")).items()})
            clear = f"{ck}=; Path=/auth; HttpOnly; Max-Age=0" + ("; SameSite=None; Secure" if SECURE else "")
            try:
                mode, owner, ident = SOC.callback(HMOD, c, prov, q, self.cookies().get(ck), URL)
                if mode == "link":
                    try: SOC.link(S, c, owner, ident)
                    except SOC.S_Err: return self.redirect(home + "?erro=ja_vinculada", {"Set-Cookie": clear})
                    return self.redirect(home + "?vinculado=" + prov, {"Set-Cookie": clear})
                u, novo = SOC.user_for(S, c, ident)
                if not u: return self.redirect(home + "?erro=sem_conta", {"Set-Cookie": clear})
                S.log(c, "hub_login", u, "hub", prov); return self.redirect(home + ("?novo=1" if novo else ""), {"Set-Cookie": [clear, self.cookie(CK_HUB, new_session(c, u), SESSION)]})
            except Err as e: return self.redirect(home + "?erro=" + quote(str(e)), {"Set-Cookie": clear})

        # ----- API para os apps -----
        def app_api(self, c, m, p):
            app = self.headers.get("X-M3D-App", ""); need(hmac.compare_digest(self.headers.get("Authorization", "").encode(), ("Bearer " + app_key(app)).encode()), "chave do app inválida", 401)
            t = untoken("usr", self.headers.get("X-M3D-Token", "")); need(t and t["app"] == app and valid_sid(c, t["sid"]), "token do usuário inválido ou vencido", 401); self.ops(c, m, p, t["u"], app)
        def ops(self, c, m, p, user, app):
            a = access(c, user, app); need(a, "app sem licença ativa", 403)
            if m == "GET" and p == "me": w = wallet(c, user); return self.out(200, {"user": user, "app": app, "balance": balance(c, w["acct"]), "spend_limit": a["spend_limit"], "spent_30d": spent(c, w["acct"], app), "currency": "TM3D"})
            if m == "POST" and p == "charge": return self.out(200, charge(c, user, app, self.js()))
            if p in ("data", "store"):
                if m == "GET": return self.out(200, {"data": data_get(c, user, app).get(p, {})})
                if m == "PUT": data_put(c, user, app, p, self.js().get("data")); return self.out(200, {"ok": True})
            raise Err(404, "não encontrado")

        # ----- gateway dos subdomínios -----
        def gateway(self, c, m, u, l):
            app, me_ = l["id"], origin(l["subdomain"])
            if u.path == "/__m3d/sso":
                t = untoken("sso", self.q.get("t", "")); fresh = False
                if t and t["app"] == app:
                    with LOCK:
                        for k in [k for k, x in USED.items() if x < time.time()]: del USED[k]
                        fresh = t["j"] not in USED; USED[t["j"]] = t["exp"]
                s = valid_sid(c, t["sid"]) if fresh else None
                if not s: return self.redirect(f"{URL}/?open={app}")
                return self.redirect(safe_path(self.q.get("p", "/")), {"Set-Cookie": self.cookie(CK_APP, token("app", {"sid": t["sid"], "app": app, "exp": s["exp"]}), int(s["exp"] - time.time()))})
            t = untoken("app", self.cookies().get(CK_APP, "")); s = valid_sid(c, t["sid"]) if t and t["app"] == app else None; path = u.path + ("?" + u.query if u.query else "")
            if not s or not access(c, s["user"], app):
                if m == "GET" and self.headers.get("Sec-Fetch-Dest", "document") == "document": return self.redirect(f"{URL}/?open={app}" if s else f"{URL}/go/{app}?" + urlencode({"p": path}))
                return self.out(403 if s else 401, MSG % ("App suspenso ou não instalado." if s else "Sua sessão terminou.", f"{URL}/?open={app}", "Voltar ao painel"), "text/html; charset=utf-8")
            if m not in ("GET", "HEAD", "OPTIONS") or "websocket" in self.headers.get("Upgrade", "").lower(): self.same_origin(me_)
            if u.path == "/__m3d/m3d.js": return self.out(200, SDK, "text/javascript; charset=utf-8")
            if u.path.startswith("/__m3d/api/"): return self.ops(c, m, u.path[len("/__m3d/api/"):], s["user"], app)
            if u.path.startswith("/__m3d/"): raise Err(404, "não encontrado")
            tg = target(c, l); need(tg, "app ainda não executável no servidor", 503)
            if tg[0] == "url": ident = {"X-M3D-User": quote(s["user"]), "X-M3D-App": app, "X-M3D-Token": token("usr", {"sid": s["sid"], "u": s["user"], "app": app, "exp": time.time() + 900}), "X-Forwarded-Host": self.headers.get("Host", ""), "X-Forwarded-Proto": _u.scheme, "X-Forwarded-For": self.ip()}; c.close(); return self.proxy(m, path, tg[1], ident, me_)
            need(m in ("GET", "HEAD"), "método não permitido", 405)
            if u.path not in ("/", "/index.html"): raise Err(404, "não encontrado")
            html = PK.web_html(S, c, app); need(html is not None, "arquivo do app não encontrado", 404)
            j = json.dumps({"id": app, "user": s["user"], "store": data_get(c, s["user"], app).get("store", {})}).replace("<", "\\u003c"); tag = "<script>" + BRIDGE % j + SDK + "</script>"
            r = re.search(r"<head[^>]*>", html, re.I) or re.search(r"<html[^>]*>", html, re.I) or re.match(r"\s*<!doctype[^>]*>", html, re.I); k = r.end() if r else 0
            self.out(200, html[:k] + tag + html[k:], "text/html; charset=utf-8", {"Content-Security-Policy": "frame-ancestors 'self' " + URL})
        def fwd_headers(self, up, ident, ws=False):
            drop = HOP | {"host", "content-length", "cookie", "forwarded"} | {x.strip().lower() for x in self.headers.get("Connection", "").split(",")}
            hs = [(k, v) for k, v in self.headers.items() if k.lower() not in drop and not k.lower().startswith(("x-m3d-", "x-forwarded-"))]
            ck = "; ".join(f"{k}={v}" for k, v in self.cookies().items() if k not in (CK_APP, CK_HUB))
            return [("Host", up.netloc)] + hs + ([("Cookie", ck)] if ck else []) + list(ident.items()) + ([("Connection", "Upgrade"), ("Upgrade", "websocket")] if ws else [("Connection", "close")])
        def proxy(self, m, path, upstream, ident, me_):
            up = urlsplit(upstream); base = up.path.rstrip("/"); port = up.port or (443 if up.scheme == "https" else 80)
            if "websocket" in self.headers.get("Upgrade", "").lower(): return self.tunnel(up, port, base + path, ident)
            need("Transfer-Encoding" not in self.headers, "envie Content-Length", 411); n = int(self.headers.get("Content-Length") or 0); need(0 <= n <= MAX_BODY, "corpo grande demais", 413)
            x = (http.client.HTTPSConnection if up.scheme == "https" else http.client.HTTPConnection)(up.hostname, port, timeout=120)
            try:
                try:
                    x.putrequest(m, base + path, skip_host=True, skip_accept_encoding=True)
                    for k, v in self.fwd_headers(up, ident): x.putheader(k, v)
                    if n or m in ("POST", "PUT", "PATCH"): x.putheader("Content-Length", str(n))
                    x.endheaders()
                    while n: ch = self.rfile.read(min(65536, n)); need(ch, "envio incompleto"); x.send(ch); n -= len(ch)
                    r = x.getresponse()
                except (OSError, http.client.HTTPException): return self.out(502, MSG % ("O app não respondeu. Ele pode estar parado.", URL, "Voltar ao painel"), "text/html; charset=utf-8")
                self.sent = True; self._st = r.status; self.send_response(r.status)
                for k, v in r.getheaders():
                    kl = k.lower()
                    if kl in HOP or kl in ("x-frame-options", "server", "date", "clear-site-data"): continue
                    if kl == "content-security-policy": v = "; ".join(d for d in v.split(";") if not d.strip().lower().startswith("frame-ancestors"))
                    if kl == "set-cookie":
                        if v.split("=")[0].strip() in (CK_APP, CK_HUB): continue
                        v = ";".join(p for p in v.split(";") if not p.strip().lower().startswith("domain="))      # um app não grava cookies para os outros
                    if kl == "location":
                        o = f"{up.scheme}://{up.netloc}"
                        if v == o or v.startswith((o + "/", o + "?")): v = me_ + (v[len(o):] or "/")
                        if base and v.startswith((me_ + base, base)): v = v.replace(base, "", 1) or "/"
                    if v.strip(): self.send_header(k, v)
                self.send_header("Content-Security-Policy", "frame-ancestors 'self' " + URL); self.end_headers(); self.close_connection = True
                if m != "HEAD":
                    while True:
                        ch = r.read1(65536)
                        if not ch: break
                        self.wfile.write(ch)
            finally: x.close()
        def tunnel(self, up, port, path, ident):
            try:
                o = socket.create_connection((up.hostname, port), timeout=15)
                if up.scheme == "https": o = ssl.create_default_context().wrap_socket(o, server_hostname=up.hostname)
            except OSError: raise Err(502, "o app não respondeu")
            self.sent = True; self._st = 101; self.close_connection = True; i = self.connection
            try:
                o.sendall((f"GET {path} HTTP/1.1\r\n" + "".join(f"{k}: {v}\r\n" for k, v in self.fwd_headers(up, ident, True)) + "\r\n").encode("latin-1"))
                i.settimeout(60); o.settimeout(60); pair = {i: o, o: i}; pend = lambda s: hasattr(s, "pending") and s.pending()
                while True:
                    rd = [s for s in pair if pend(s)] or select.select(list(pair), [], [], 300)[0]
                    if not rd: return
                    for s in rd:
                        b = s.recv(65536)
                        if not b: return
                        pair[s].sendall(b)
            except (OSError, ssl.SSLError): pass
            finally: o.close()
    return Hub

# ---------- visões ----------
def app_card(c, l): return {k: l[k] for k in ("id", "name", "icon", "description", "tagline", "category", "price", "billing", "subdomain", "spend_default")} | {"url": origin(l["subdomain"])}
def me(c, user):
    sync(c, user); w = wallet(c, user); acct = w["acct"]; mine, store, only = [], [], []; mem = user_apps(c, user); rows = {r["app"]: r for r in c.execute("SELECT * FROM hub_installs WHERE user=?", (user,))}
    for l in c.execute("SELECT h.*, a.name, a.icon, a.description, a.kinds FROM hub_apps h JOIN apps a ON a.id=h.id ORDER BY a.name").fetchall():
        a = access(c, user, l["id"]); i = rows.get(l["id"]); tg = target(c, l)
        if a and tg: mine.append(app_card(c, l) | {"expires": a["expires"], "license": a["billing"], "paid": a["price"], "auto_renew": bool(a["auto_renew"]), "spend_limit": a["spend_limit"], "spent_30d": spent(c, acct, l["id"])})
        own = bool(i and i["state"] == "removed" and (i["expires"] is None or i["expires"] > time.time()))
        if tg and l["status"] != "suspended" and (visible(c, user, l) or a or own): store.append(app_card(c, l) | {"installed": bool(a), "owned": own, "suspended": bool(i and i["state"] == "suspended")})
    ids = {x["id"] for x in mine}; only = [{"id": r["id"], "name": r["name"], "icon": r["icon"]} for r in c.execute("SELECT * FROM apps ORDER BY name") if r["id"] in mem and r["id"] not in ids]
    mv = [{"id": r["id"], "ts": r["ts"], "amount": r["amount"] if r["credit"] == acct else -r["amount"], "kind": r["kind"], "app": r["app"], "memo": r["memo"]} for r in c.execute("SELECT * FROM hub_ledger WHERE debit=? OR credit=? ORDER BY id DESC LIMIT 100", (acct, acct))]
    od = [{k: r[k] for k in ("id", "credits", "cents", "status", "created")} | {"checkout": (r["url"] or checkout(r["id"], r["cents"], "Créditos TM3D")) if r["status"] == "pendente" else None} for r in c.execute("SELECT * FROM hub_orders WHERE acct=? ORDER BY created DESC LIMIT 20", (acct,))]
    return {"user": user, "balance": balance(c, acct), "frozen": bool(w["frozen"]), "apps": mine, "store": store, "station_only": only, "ledger": mv, "orders": od, "packs": [dict(r) for r in c.execute("SELECT id,name,credits,cents FROM hub_packs WHERE active=1 ORDER BY cents")],
            "pay": {"name": PAY["nome"], "online": bool(PROVIDER)}, "data": [{"app": r["app"], "bytes": len(r["blob"]) - 28, "ts": r["ts"]} for r in c.execute("SELECT * FROM hub_data WHERE user=?", (user,))]}
def export(c, user):
    x = me(c, user); w = wallet(c, user)["acct"]
    return {"user": user, "balance_tm3d": x["balance"], "apps": x["apps"], "orders": x["orders"], "ledger": [dict(r) for r in c.execute("SELECT id,ts,kind,app,memo,amount,CASE WHEN credit=? THEN 'entrada' ELSE 'saida' END sentido FROM hub_ledger WHERE debit=? OR credit=? ORDER BY id", (w, w, w))], "data": {r[0]: data_get(c, user, r[0]) for r in c.execute("SELECT app FROM hub_data WHERE user=?", (user,)).fetchall()}}

# ---------- administração (console) ----------
def admin(h, c, m, P, t, S):
    """Rotas /admin/hub/*. Devolve (código, objeto)."""
    who = t["a"]; log = lambda k, u="", d="": S.log(c, k, u, "", f"{d} por {who}")
    try:
        if m == "GET" and len(P) == 2: return 200, admin_view(c)
        if m == "GET" and P[2:] == ["verify"]: r = verify(c); log("hub_audit", "", "íntegro" if r["ok"] else "FALHA"); return 200, r
        need(m == "POST" and len(P) >= 3, "não encontrado", 404); b = h.body(); need(isinstance(b, dict), "JSON inválido")
        if P[2] == "apps" and len(P) == 3: return 200, save_app(c, b, log)
        if P[2] == "apps" and len(P) == 5:
            app = P[3]; need(listing(c, app), "app não encontrado no marketplace", 404)
            if P[4] == "user":
                u = str(b.get("user")); need(c.execute("SELECT 1 FROM users WHERE name=?", (u,)).fetchone(), "usuário não encontrado", 404)
                if isinstance(b.get("allow"), bool): c.execute("INSERT OR IGNORE INTO hub_allow VALUES(?,?)" if b["allow"] else "DELETE FROM hub_allow WHERE app=? AND user=?", (app, u)); c.commit(); log("hub_allow", u, f"{app}={b['allow']}")
                if isinstance(b.get("installed"), bool): grant(c, u, app, b["installed"]); log("hub_grant", u, f"{app}={b['installed']}")
                return 200, {"ok": True}
            if P[4] == "key": log("hub_key_shown", "", app); return 200, {"key": app_key(app), "api": URL + "/app/v1"}
            if P[4] == "delete":
                need(listing(c, app)["upstream"], "para remover um app de pacote, desinstale o pacote"); 
                with tx(c):
                    c.execute("DELETE FROM hub_apps WHERE id=?", (app,)); c.execute("DELETE FROM apps WHERE id=?", (app,)); c.execute("DELETE FROM hub_allow WHERE app=?", (app,)); c.execute("DELETE FROM hub_installs WHERE app=?", (app,))
                log("hub_app_deleted", "", app); return 200, {"ok": True}
        if P[2] == "users" and len(P) == 5 and P[4] == "email":
            u, e = P[3], str(b.get("email", "")).lower().strip(); need(c.execute("SELECT 1 FROM users WHERE name=?", (u,)).fetchone(), "usuário não encontrado", 404)
            with tx(c):
                c.execute("DELETE FROM hub_emails WHERE user=?", (u,))
                if e:
                    need(SOC.EMAIL_RE.match(e), "e-mail inválido"); o = c.execute("SELECT user FROM hub_emails WHERE email=?", (e,)).fetchone(); need(not o, f"e-mail já usado por {o[0] if o else ''}", 409)
                    c.execute("INSERT INTO hub_emails VALUES(?,?)", (e, u))
            log("hub_email", u, e or "removido"); return 200, {"ok": True}
        if P[2] == "packs" and len(P) == 3:
            i, nm = str(b.get("id", "")), str(b.get("name", ""))[:40]; need(PK.ID_RE.match(i) and nm, "id e nome são obrigatórios"); need(is_int(b.get("credits"), 1, 10**7) and is_int(b.get("cents"), 1, 10**8), "créditos e preço devem ser positivos")
            c.execute("INSERT INTO hub_packs VALUES(?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET name=excluded.name,credits=excluded.credits,cents=excluded.cents,active=excluded.active", (i, nm, b["credits"], b["cents"], int(b.get("active", True) is True))); c.commit(); log("hub_pack", "", f"{i} {b['credits']} TM3D"); return 200, {"ok": True}
        if P[2] == "orders" and len(P) == 5:
            if P[4] == "confirm": ok = pay_order(c, P[3], "manual", "manual:" + P[3]); log("hub_credit", "", P[3]) if ok else None; return 200, {"ok": True}
            if P[4] == "cancel": n = c.execute("UPDATE hub_orders SET status='cancelado' WHERE id=? AND status='pendente'", (P[3],)).rowcount; c.commit(); need(n, "pedido não está pendente", 409); log("hub_order_cancel", "", P[3]); return 200, {"ok": True}
            if P[4] == "refund": need((c.execute("SELECT payment_id FROM hub_orders WHERE id=?", (P[3],)).fetchone() or [""])[0] in (None, "", "manual:" + P[3]) or PROVIDER == "externo", f"devolva o dinheiro no painel do {PAY['nome']}; os créditos saem daqui sozinhos", 409); refund_order(c, P[3]); log("hub_refund", "", P[3]); return 200, {"ok": True}
        if P[2] == "wallets" and len(P) == 4:
            u = P[3]; need(c.execute("SELECT 1 FROM users WHERE name=?", (u,)).fetchone(), "usuário não encontrado", 404); w = wallet(c, u)
            if isinstance(b.get("frozen"), bool): c.execute("UPDATE hub_wallets SET frozen=? WHERE user=?", (int(b["frozen"]), u)); c.commit(); log("hub_freeze", u, str(b["frozen"])); return 200, {"ok": True}
            n, memo = b.get("amount"), str(b.get("memo", "")).strip(); need(is_int(n, -10**6, 10**6) and n != 0, "valor inteiro diferente de zero"); need(memo, "informe o motivo do ajuste")
            with tx(c): post(c, "ajuste:" + secrets.token_hex(8), *(("sys:ajuste", w["acct"]) if n > 0 else (w["acct"], "sys:ajuste")), abs(n), "ajuste", "", memo)
            log("hub_adjust", u, f"{n:+d} TM3D: {memo}"); return 200, {"ok": True, "balance": balance(c, w["acct"])}
        raise Err(404, "não encontrado")
    except Err as e: return e.code, {"error": str(e)}
def save_app(c, b, log):
    i = str(b.get("id", "")); need(PK.ID_RE.match(i), "id inválido (a-z, 0-9 e hífen)"); cur = c.execute("SELECT * FROM hub_apps WHERE id=?", (i,)).fetchone(); up = str(b.get("upstream", cur["upstream"] if cur else "")).strip().rstrip("/")
    g = lambda k, d: b.get(k, cur[k] if cur else d); sub, price, bill = str(g("subdomain", i)).lower(), g("price", 0), g("billing", "free")
    need(SUB_RE.match(sub) and sub not in RESERVED, "subdomínio inválido ou reservado"); need(not c.execute("SELECT 1 FROM hub_apps WHERE subdomain=? AND id<>?", (sub, i)).fetchone(), "subdomínio já usado por outro app", 409)
    need(bill in BILL and g("visibility", "restricted") in VIS and g("status", "draft") in STAT, "cobrança, visibilidade ou estado inválidos"); need(is_int(price, 0, 10**6) and is_int(g("spend_default", 0), 0, 10**6), "preço e limite devem ser inteiros"); need(bill == "free" or price > 0, "defina um preço maior que zero ou use gratuito"); price = 0 if bill == "free" else price
    with tx(c):
        own = cur["own_row"] if cur else 0
        if up:
            x = urlsplit(up); need(x.scheme in ("http", "https") and x.hostname and not x.username and not x.query and not x.fragment, "URL de origem inválida (http ou https)"); need(x.hostname != HOST and not x.hostname.endswith("." + APPS_DOMAIN), "a origem não pode ser o próprio hub")
            need(cur and cur["upstream"] or not c.execute("SELECT 1 FROM apps WHERE id=?", (i,)).fetchone(), "já existe um app com este id", 409); need(str(b.get("name", "")) or cur, "nome obrigatório")
            own = ensure_row(c, i, str(b.get("name", ""))[:40], str(b.get("icon", "🌐"))[:8], str(b.get("description", ""))[:200]) or own
        else: need(cur, "instale primeiro o pacote deste app", 404)
        c.execute("INSERT OR REPLACE INTO hub_apps VALUES(?,?,?,?,?,?,?,?,?,?,?,?)", (i, sub, price, bill, str(g("category", ""))[:30], str(g("tagline", ""))[:120], g("visibility", "restricted"), g("status", "draft"), up, g("spend_default", 0), own, time.time()))
        l = listing(c, i); need(l and (l["status"] != "published" or target(c, l)), "o app não tem tela para publicar (sem porta nem web)", 409)
    log("hub_app_saved", "", f"{i} {g('status', 'draft')} {price} TM3D"); return {"ok": True, "url": origin(sub)}
def admin_view(c):
    apps = []
    for l in c.execute("SELECT h.*, a.name, a.icon, a.description, a.kinds FROM hub_apps h JOIN apps a ON a.id=h.id ORDER BY a.name").fetchall():
        mem = [r["name"] for r in c.execute("SELECT name, apps FROM users") if l["id"] in json.loads(r["apps"])]
        apps.append({**dict(l), "url": origin(l["subdomain"]), "installed": mem, "allow": [r[0] for r in c.execute("SELECT user FROM hub_allow WHERE app=?", (l["id"],))], "revenue": balance(c, "app:" + l["id"]), "ready": bool(target(c, l))})
    ws = {r["user"]: r for r in c.execute("SELECT * FROM hub_wallets")}
    return {"config": {"url": URL, "apps_domain": "*." + APPS_DOMAIN, "tls": SECURE, "pay": PAY["nome"] + (" (modo de teste)" if PROVIDER == "stripe" and "_test_" in STRIPE[:9] else ""), "pay_online": bool(PROVIDER)}, "apps": apps, "packs": [dict(r) for r in c.execute("SELECT * FROM hub_packs ORDER BY cents")],
            "orders": [dict(r) for r in c.execute("SELECT id,user,pack,credits,cents,status,created,via FROM hub_orders ORDER BY status='pendente' DESC, created DESC LIMIT 100")],
            "emails": {r[1]: r[0] for r in c.execute("SELECT email, user FROM hub_emails")}, "identities": {u: [r[0] for r in c.execute("SELECT provider FROM hub_identities WHERE user=?", (u,))] for (u,) in c.execute("SELECT DISTINCT user FROM hub_identities").fetchall()}, "signup": SOC.OPEN,
            "wallets": [{"user": u[0], "balance": balance(c, ws[u[0]]["acct"]) if u[0] in ws else 0, "frozen": bool(u[0] in ws and ws[u[0]]["frozen"])} for u in c.execute("SELECT name FROM users ORDER BY name").fetchall()],
            "totals": {"emitidos": -balance(c, "sys:emissao"), "ajustes": -balance(c, "sys:ajuste"), "em_carteiras": sum(balance(c, w["acct"]) for w in ws.values()), "consumidos": c.execute("SELECT COALESCE(SUM(balance),0) FROM hub_accounts WHERE acct LIKE 'app:%'").fetchone()[0]}}

HMOD = sys.modules[__name__]

# ---------- início ----------
def start(S):
    if sys.platform == "linux":
        try: import ctypes; ctypes.CDLL(None).prctl(4, 0, 0, 0, 0)      # apps do mesmo usuário não leem as chaves em /proc/PID/environ
        except Exception: pass
    vault(); c = S.db(); init(c); PK.ensure(c)
    for r in c.execute("SELECT manifest FROM packages").fetchall(): on_package(c, json.loads(r[0]))      # pacotes instalados antes da 0.6.0
    c.commit(); c.close()
    def run(bind, port, internal):
        srv = type("HubSrv", (S.Srv,), {"request_queue_size": 64})((bind, port), make_handler(S, internal))
        if not internal and not PLAIN and CERT and KEY:
            x = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER); x.minimum_version = ssl.TLSVersion.TLSv1_2; x.load_cert_chain(CERT, KEY); srv.socket = x.wrap_socket(srv.socket, server_side=True, do_handshake_on_connect=False)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
    run(BIND, PORT, False); run("127.0.0.1", API_PORT, True)
    def loop():
        while True:
            time.sleep(600); c = S.db()
            try:
                sync(c)
                for o in c.execute("SELECT * FROM hub_orders WHERE status='pendente' AND session IS NOT NULL AND created>?", (time.time() - 2 * 86400,)).fetchall(): check_order(S, c, o)      # cobre webhook perdido
            except Exception as e: print("hub: renovação falhou:", e, file=sys.stderr)
            finally: c.close()
    threading.Thread(target=loop, daemon=True).start(); print(f"Hub :{PORT} | {URL} | apps em *.{APPS_DOMAIN}")
