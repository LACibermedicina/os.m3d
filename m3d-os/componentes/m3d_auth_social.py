"""OS.m3d.pro - entrada no painel com Google, Microsoft, Apple e e-mail (link mágico).

Cada provedor aparece no painel só quando configurado:
  Google ..... M3D_GOOGLE_CLIENT_ID, M3D_GOOGLE_CLIENT_SECRET
  Microsoft .. M3D_MS_CLIENT_ID, M3D_MS_CLIENT_SECRET (M3D_MS_TENANT, padrão "common")
  Apple ...... M3D_APPLE_CLIENT_ID (Services ID), M3D_APPLE_TEAM_ID, M3D_APPLE_KEY_ID, M3D_APPLE_KEY (arquivo .p8)
  E-mail ..... M3D_SMTP_HOST, M3D_SMTP_PORT (587), M3D_SMTP_USER, M3D_SMTP_PASS, M3D_SMTP_FROM
Endereço de retorno a cadastrar em cada provedor: <M3D_HUB_URL>/auth/<google|microsoft|apple>/callback
Cadastro: M3D_HUB_CADASTRO=aberto (padrão; qualquer pessoa cria conta) ou convite (só e-mails cadastrados no console)."""
import base64, email.message, hashlib, json, os, re, secrets, smtplib, ssl, sys, threading, time, urllib.error, urllib.request
from urllib.parse import urlencode
E = os.environ.get
EMAIL_RE = re.compile(r"^[^@\s]{1,64}@[A-Za-z0-9.-]{1,190}\.[A-Za-z]{2,24}$")
OPEN = E("M3D_HUB_CADASTRO", "aberto") != "convite"
PROV = {
    "google": {"nome": "Google", "id": E("M3D_GOOGLE_CLIENT_ID", ""), "segredo": E("M3D_GOOGLE_CLIENT_SECRET", ""), "auth": "https://accounts.google.com/o/oauth2/v2/auth",
               "token": "https://oauth2.googleapis.com/token", "scope": "openid email profile", "iss": ("https://accounts.google.com", "accounts.google.com"), "email_confiavel": True},
    "microsoft": {"nome": "Microsoft", "id": E("M3D_MS_CLIENT_ID", ""), "segredo": E("M3D_MS_CLIENT_SECRET", ""), "auth": f"https://login.microsoftonline.com/{E('M3D_MS_TENANT', 'common')}/oauth2/v2.0/authorize",
                  "token": f"https://login.microsoftonline.com/{E('M3D_MS_TENANT', 'common')}/oauth2/v2.0/token", "scope": "openid email profile", "iss": None, "email_confiavel": False},
    "apple": {"nome": "Apple", "id": E("M3D_APPLE_CLIENT_ID", ""), "segredo": "", "auth": "https://appleid.apple.com/auth/authorize", "token": "https://appleid.apple.com/auth/token",
              "scope": "name email", "iss": ("https://appleid.apple.com",), "email_confiavel": True},
}
SMTP = {k: E("M3D_SMTP_" + k.upper(), "") for k in ("host", "port", "user", "pass", "from")}
SMTP_SEG = E("M3D_SMTP_SEGURANCA", "")      # starttls (padrão), ssl (porta 465) ou nenhuma (relé local, ex.: postfix em 127.0.0.1)
for _p, _v in PROV.items():                  # endereços alternativos (testes ou nuvem soberana)
    _v["token"] = E(f"M3D_{_p.upper()}_TOKEN_URL", _v["token"])
LOCK = threading.Lock(); SENT = {}

def ready(p):
    if p == "apple": return bool(PROV["apple"]["id"] and E("M3D_APPLE_TEAM_ID") and E("M3D_APPLE_KEY_ID") and E("M3D_APPLE_KEY") and os.path.exists(E("M3D_APPLE_KEY")))
    return p in PROV and bool(PROV[p]["id"] and PROV[p]["segredo"])
def config(): return {"providers": [{"id": p, "name": v["nome"]} for p, v in PROV.items() if ready(p)], "email_link": bool(SMTP["host"] and SMTP["from"]), "signup": OPEN}

def init(c):
    c.executescript("""
    CREATE TABLE IF NOT EXISTS hub_identities(provider TEXT, sub TEXT, user TEXT, email TEXT, created REAL, PRIMARY KEY(provider, sub));
    CREATE TABLE IF NOT EXISTS hub_emails(email TEXT PRIMARY KEY, user TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS hub_oauth(state TEXT PRIMARY KEY, provider TEXT, verifier TEXT, nonce TEXT, browser TEXT, mode TEXT, user TEXT, exp REAL);
    CREATE TABLE IF NOT EXISTS hub_magic(jti TEXT PRIMARY KEY, exp REAL);"""); c.commit()

def b64u(b): return base64.urlsafe_b64encode(b).rstrip(b"=").decode()
def apple_secret():
    """client_secret da Apple: JWT ES256 assinado com a chave .p8."""
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature
    k = serialization.load_pem_private_key(open(E("M3D_APPLE_KEY"), "rb").read(), None); now = int(time.time())
    m = b64u(json.dumps({"alg": "ES256", "kid": E("M3D_APPLE_KEY_ID")}).encode()) + "." + b64u(json.dumps({"iss": E("M3D_APPLE_TEAM_ID"), "iat": now, "exp": now + 300, "aud": "https://appleid.apple.com", "sub": PROV["apple"]["id"]}).encode())
    r, s = decode_dss_signature(k.sign(m.encode(), ec.ECDSA(hashes.SHA256()))); return m + "." + b64u(r.to_bytes(32, "big") + s.to_bytes(32, "big"))
def claims(tok):
    try: return json.loads(base64.urlsafe_b64decode(tok.split(".")[1] + "=" * (-len(tok.split(".")[1]) % 4)))
    except Exception: return None

def start(H, c, p, mode, user, url):
    """Redireciona ao provedor. O estado fica no servidor, preso ao navegador por um cookie (a Apple volta por POST entre sites)."""
    H.need(ready(p), "entrada por este provedor não está configurada", 404)
    st, ver, nonce, br = (secrets.token_urlsafe(24) for _ in range(4))
    c.execute("DELETE FROM hub_oauth WHERE exp<?", (time.time(),))
    c.execute("INSERT INTO hub_oauth VALUES(?,?,?,?,?,?,?,?)", (st, p, ver, nonce, hashlib.sha256(br.encode()).hexdigest(), mode, user or "", time.time() + 600)); c.commit()
    v = PROV[p]; q = {"client_id": v["id"], "redirect_uri": f"{url}/auth/{p}/callback", "response_type": "code", "scope": v["scope"], "state": st, "nonce": nonce}
    if p == "apple": q["response_mode"] = "form_post"
    else: q.update(code_challenge=b64u(hashlib.sha256(ver.encode()).digest()), code_challenge_method="S256")
    if p == "google": q["prompt"] = "select_account"
    if p == "microsoft": q["prompt"] = "select_account"
    return v["auth"] + "?" + urlencode(q), br

def callback(H, c, p, q, browser, url):
    """Devolve (modo, usuário-da-sessão-ou-None, identidade) ou levanta H.Err com uma chave curta de erro."""
    st = str(q.get("state", "")); r = c.execute("SELECT * FROM hub_oauth WHERE state=?", (st,)).fetchone()
    if r: c.execute("DELETE FROM hub_oauth WHERE state=?", (st,)); c.commit()
    if not r or r["provider"] != p or r["exp"] < time.time() or not browser or hashlib.sha256(browser.encode()).hexdigest() != r["browser"]: raise H.Err(400, "sessao_expirada")
    if q.get("error"): raise H.Err(400, "cancelado")
    v = PROV[p]; f = {"client_id": v["id"], "client_secret": apple_secret() if p == "apple" else v["segredo"], "code": str(q.get("code", "")), "grant_type": "authorization_code", "redirect_uri": f"{url}/auth/{p}/callback"}
    if p != "apple": f["code_verifier"] = r["verifier"]
    try:
        with urllib.request.urlopen(urllib.request.Request(v["token"], data=urlencode(f).encode(), headers={"Accept": "application/json", "Content-Type": "application/x-www-form-urlencoded"}), timeout=20) as x: t = json.load(x)
    except (urllib.error.URLError, OSError, ValueError) as e: print("auth:", p, type(e).__name__, getattr(e, "code", ""), file=sys.stderr); raise H.Err(502, "provedor")
    # o id_token vem direto do provedor por TLS (OIDC 3.1.3.7): confere-se destinatário, validade, nonce e emissor
    k = claims(t.get("id_token", "")) or {}; aud = k.get("aud"); aud = aud if isinstance(aud, list) else [aud]
    if v["id"] not in aud or k.get("exp", 0) < time.time() - 60 or k.get("nonce") != r["nonce"] or not k.get("sub") or (v["iss"] and k.get("iss") not in v["iss"]) or (p == "microsoft" and not str(k.get("iss", "")).startswith("https://login.microsoftonline.com/")):
        raise H.Err(400, "token")
    em = str(k.get("email") or k.get("preferred_username") or "").lower().strip()
    ok_email = bool(EMAIL_RE.match(em)) and v["email_confiavel"] and str(k.get("email_verified", "")).lower() == "true"
    return r["mode"], r["user"] or None, {"provider": p, "sub": str(k["sub"]), "email": em if EMAIL_RE.match(em) else "", "verified": ok_email}

def new_username(c, base):
    b = re.sub(r"[^a-z0-9._-]", "", base.lower().split("@")[0].replace("+", "."))[:24].strip("._-") or "usuario"
    if len(b) < 2: b += "01"
    n, s = 1, b
    while c.execute("SELECT 1 FROM users WHERE name=?", (s,)).fetchone(): n += 1; s = f"{b}{n}"
    return s
def user_for(S, c, ident):
    """Conta da identidade: já vinculada, mesmo e-mail confirmado, ou nova (cadastro aberto)."""
    r = c.execute("SELECT user FROM hub_identities WHERE provider=? AND sub=?", (ident["provider"], ident["sub"])).fetchone()
    if r and c.execute("SELECT 1 FROM users WHERE name=?", (r[0],)).fetchone(): return r[0], False
    u = None
    if ident["verified"]:
        e = c.execute("SELECT user FROM hub_emails WHERE email=?", (ident["email"],)).fetchone(); u = e[0] if e and c.execute("SELECT 1 FROM users WHERE name=?", (e[0],)).fetchone() else None
    novo = False
    if not u:
        if not OPEN: return None, False
        u = new_username(c, ident["email"] or ident["provider"]); S.set_user(c, u, secrets.token_urlsafe(32), []); novo = True; S.log(c, "hub_signup", u, "", ident["provider"])
        if ident["verified"]: c.execute("INSERT OR IGNORE INTO hub_emails VALUES(?,?)", (ident["email"], u))
    if ident["provider"] != "email": c.execute("INSERT OR REPLACE INTO hub_identities VALUES(?,?,?,?,?)", (ident["provider"], ident["sub"], u, ident["email"], time.time()))
    c.commit(); return u, novo
def link(S, c, user, ident):
    r = c.execute("SELECT user FROM hub_identities WHERE provider=? AND sub=?", (ident["provider"], ident["sub"])).fetchone()
    if r and r[0] != user: raise S_Err("ja_vinculada")
    c.execute("INSERT OR REPLACE INTO hub_identities VALUES(?,?,?,?,?)", (ident["provider"], ident["sub"], user, ident["email"], time.time())); c.commit(); S.log(c, "hub_identity_linked", user, "", ident["provider"])
class S_Err(Exception): pass

# ---------- e-mail ----------
def send_link(H, c, addr, url, ip):
    addr = addr.lower().strip(); H.need(EMAIL_RE.match(addr), "e-mail inválido")
    with LOCK:
        now = time.time(); [SENT.pop(k) for k in [k for k, v in SENT.items() if v[-1] < now - 600]]
        q = SENT.setdefault(addr, []); q[:] = [t for t in q if t > now - 600]; i = SENT.setdefault("ip:" + ip, []); i[:] = [t for t in i if t > now - 600]
        H.need(len(q) < 3 and len(i) < 10, "muitos pedidos; aguarde alguns minutos", 429); q.append(now); i.append(now)
    tem = c.execute("SELECT user FROM hub_emails WHERE email=?", (addr,)).fetchone()
    if not tem and not OPEN: return      # sem revelar quem tem conta
    t = H.token("mail", {"e": addr, "j": secrets.token_hex(12), "exp": time.time() + 900}); link_ = f"{url}/?entrar={t}"
    m = email.message.EmailMessage(); m["From"], m["To"], m["Subject"] = SMTP["from"], addr, "Seu link de acesso ao m3d.pro"
    m.set_content(f"Use o link abaixo para {'entrar' if tem else 'criar sua conta e entrar'} no m3d.pro. Ele vale por 15 minutos e funciona uma vez.\n\n{link_}\n\nSe você não pediu, ignore esta mensagem.")
    def go():
        try:
            p = int(SMTP["port"] or 587); ctx = ssl.create_default_context(); seg = SMTP_SEG or ("ssl" if p == 465 else "starttls")
            with (smtplib.SMTP_SSL(SMTP["host"], p, context=ctx, timeout=20) if seg == "ssl" else smtplib.SMTP(SMTP["host"], p, timeout=20)) as s:
                if seg == "starttls": s.starttls(context=ctx)
                if SMTP["user"]: s.login(SMTP["user"], SMTP["pass"])
                s.send_message(m)
        except Exception as e: print("smtp:", type(e).__name__, e, file=sys.stderr)
    threading.Thread(target=go, daemon=True).start()
def finish_link(H, S, c, tok):
    t = H.untoken("mail", str(tok)); H.need(t, "link vencido ou inválido; peça outro", 401)
    c.execute("DELETE FROM hub_magic WHERE exp<?", (time.time(),))
    try: c.execute("INSERT INTO hub_magic VALUES(?,?)", (t["j"], t["exp"])); c.commit()
    except Exception: raise H.Err(401, "este link já foi usado; peça outro")
    u, novo = user_for(S, c, {"provider": "email", "sub": t["e"], "email": t["e"], "verified": True}); H.need(u, "não há conta para este e-mail; peça um convite ao administrador", 403)
    return u, novo
