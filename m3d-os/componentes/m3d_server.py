#!/usr/bin/env python3
"""OS.m3d.pro - m3d-server v0.6: boot SRP + mTLS, perfis, console web com 2FA e hub de soluções (m3d_hub.py).
API dos dispositivos: M3D_API_PORT (8000) | Console/admin: M3D_ADMIN_PORT (8443)
TLS: M3D_CERT, M3D_KEY | mTLS por dispositivo na API: M3D_CA (CA que assina os certificados)
Primeiro uso: python3 m3d_server.py --init-admin NOME   (e opcionalmente --demo)"""
import base64, collections, hashlib, hmac, ipaddress, json, os, re, secrets, sqlite3, ssl, sys, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs
import m3d_auth as A
import m3d_admin_ext as X
import m3d_packages as PK
import m3d_hub as HUB

DB = os.environ.get("M3D_DB", "m3d.db")
SECRET = os.environ.get("M3D_SECRET") or secrets.token_hex(32)
API_PORT, ADMIN_PORT = int(os.environ.get("M3D_API_PORT", 8000)), int(os.environ.get("M3D_ADMIN_PORT", 8443))
CERT, KEY, CA = (os.environ.get(k) for k in ("M3D_CERT", "M3D_KEY", "M3D_CA"))
HERE = os.path.dirname(os.path.abspath(__file__))
TTL, MAX_FAILS, WINDOW, SESSION = 900, 5, 600, 1800
KINDS = ("desktop", "phone", "watch")
PUBLIC_URL = os.environ.get("M3D_PUBLIC_URL", "https://localhost:8000")
APPS_DIR = os.environ.get("M3D_APPS_DIR", os.path.join(HERE, "apps-store")); PKI_DIR = os.environ.get("M3D_PKI_DIR", os.path.join(HERE, "pki")); MAX_UPLOAD = 1 << 30
ALLOW = [ipaddress.ip_network(x.strip(), strict=False) for x in os.environ.get("M3D_ADMIN_ALLOW", "").split(",") if x.strip()]
ICONS = {"agenda": "📅", "chat": "💬", "mapa": "🗺️", "estoque": "📦", "os": "🛠️", "rede": "📡", "tickets": "📋", "cofre": "🔐", "metricas": "📊"}
CATALOG = {"agenda": KINDS, "chat": KINDS, "mapa": ("phone", "watch"), "estoque": ("phone", "desktop"),
           "os": ("desktop",), "rede": ("desktop",), "tickets": ("desktop", "phone"),
           "cofre": ("desktop", "phone"), "metricas": ("desktop", "watch")}
SETTINGS_DEF = {"max_fails": MAX_FAILS, "lockout_s": WINDOW, "token_ttl": TTL, "session_s": SESSION, "offline_cache_h": 24}
PEND = {}
T0 = time.time()
class Metrics:
    """Métricas de desempenho em memória: buckets de 1 s com requisições, erros e latências."""
    def __init__(s): s.lock = threading.Lock(); s.b = collections.OrderedDict(); s.tot = {"api": 0, "adm": 0, "err": 0}; s.cpu = 0.0; s.prev = (time.time(), time.process_time())
    def add(s, kind, dt, status):
        sec = int(time.time())
        with s.lock:
            e = s.b.setdefault(sec, {"api": 0, "adm": 0, "err": 0, "lat": []}); e[kind] += 1; e["lat"].append(dt); s.tot[kind] += 1
            if status >= 400: e["err"] += 1; s.tot["err"] += 1
            while len(s.b) > 180: s.b.popitem(last=False)
    def snapshot(s, c):
        now, n = int(time.time()), 60
        with s.lock: rows = [s.b.get(now - i) for i in range(n - 1, -1, -1)]; tot = dict(s.tot)
        ser = lambda f: [f(r) if r else 0 for r in rows]; lat = sorted(x for r in rows if r for x in r["lat"])
        q = lambda p: round(lat[min(len(lat) - 1, int(len(lat) * p))] * 1000, 1) if lat else 0
        t, cp = time.time(), time.process_time()
        with s.lock:
            if t - s.prev[0] >= 1: s.cpu = round(100 * (cp - s.prev[1]) / (t - s.prev[0]), 1); s.prev = (t, cp)
        rss = None
        try: rss = round(int(open("/proc/self/statm").read().split()[1]) * os.sysconf("SC_PAGE_SIZE") / 1048576, 1)
        except Exception:
            try: import resource; rss = round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / (1048576 if sys.platform == "darwin" else 1024), 1)
            except Exception: pass
        try: load = [round(x, 2) for x in os.getloadavg()]
        except Exception: load = None
        ev = lambda ks, w: c.execute("SELECT COUNT(*) FROM events WHERE kind IN (%s) AND ts>?" % ",".join("?" * len(ks)), (*ks, time.time() - w)).fetchone()[0]
        return {"t": now, "series": {"api": ser(lambda r: r["api"]), "adm": ser(lambda r: r["adm"]), "err": ser(lambda r: r["err"]), "avg_ms": ser(lambda r: round(sum(r["lat"]) / len(r["lat"]) * 1000, 1) if r["lat"] else 0)},
                "p50": q(.5), "p95": q(.95), "p99": q(.99), "cpu_pct": s.cpu, "rss_mb": rss, "threads": threading.active_count(), "load": load, "uptime_s": int(time.time() - T0),
                "db_kb": round(os.path.getsize(DB) / 1024, 1) if os.path.exists(DB) else 0, "sessoes_srp_pendentes": len(PEND), "total": tot,
                "estacoes_online": c.execute("SELECT COUNT(*) FROM devices WHERE revoked=0 AND last_boot>?", (time.time() - 900,)).fetchone()[0],
                "boots_min": ev(("boot_ok",), 60), "falhas_min": ev(("login_fail", "lockout", "revoked_boot", "mtls_mismatch"), 60)}
METRICS = Metrics()   # sessões SRP em andamento

def db():
    c = sqlite3.connect(DB, timeout=10); c.row_factory = sqlite3.Row; return c
def init():
    c = db(); c.executescript("""
    CREATE TABLE IF NOT EXISTS users(name TEXT PRIMARY KEY, salt TEXT, v TEXT, apps TEXT DEFAULT '[]', theme TEXT DEFAULT 'dark', data TEXT DEFAULT '{}');
    CREATE TABLE IF NOT EXISTS admins(name TEXT PRIMARY KEY, salt BLOB, hash BLOB, totp TEXT);
    CREATE TABLE IF NOT EXISTS devices(id TEXT PRIMARY KEY, kind TEXT, user TEXT, version TEXT, last_boot REAL, revoked INTEGER DEFAULT 0);
    CREATE TABLE IF NOT EXISTS events(ts REAL, kind TEXT, user TEXT, device TEXT, detail TEXT);
    CREATE TABLE IF NOT EXISTS apps(id TEXT PRIMARY KEY, name TEXT, icon TEXT, kinds TEXT, description TEXT DEFAULT '');
    CREATE TABLE IF NOT EXISTS settings(k TEXT PRIMARY KEY, v TEXT);
    CREATE TABLE IF NOT EXISTS admin_links(hash TEXT PRIMARY KEY, name TEXT, exp REAL, used REAL DEFAULT 0);""")
    if not c.execute("SELECT 1 FROM apps").fetchone():
        for k, v in CATALOG.items(): c.execute("INSERT INTO apps VALUES(?,?,?,?,?)", (k, k.capitalize(), ICONS.get(k, "▫️"), json.dumps(list(v)), ""))
    if "temp_exp" not in {x[1] for x in c.execute("PRAGMA table_info(admins)")}: c.execute("ALTER TABLE admins ADD COLUMN temp_exp REAL DEFAULT 0")
    c.commit(); HUB.init(c); c.close()
def catalog(c): return {r["id"]: tuple(json.loads(r["kinds"])) for r in c.execute("SELECT * FROM apps")}
def cfg(c, k):
    r = c.execute("SELECT v FROM settings WHERE k=?", (k,)).fetchone()
    return int(r[0]) if r else SETTINGS_DEF[k]
def log(c, kind, user="", device="", detail=""):
    c.execute("INSERT INTO events VALUES(?,?,?,?,?)", (time.time(), kind, user, device, detail)); c.commit()
def scr(pw, salt): return hashlib.scrypt(pw.encode(), salt=salt, n=2**14, r=8, p=1, dklen=32)
def set_user(c, name, pw=None, apps=None):
    if pw:
        salt = os.urandom(16); v = format(A.verifier(name, pw, salt), "x")
        c.execute("INSERT INTO users(name,salt,v,apps) VALUES(?,?,?,'[]') ON CONFLICT(name) DO UPDATE SET salt=?,v=?", (name, salt.hex(), v, salt.hex(), v))
    if apps is not None: c.execute("UPDATE users SET apps=? WHERE name=?", (json.dumps(apps), name))
    c.commit()
def sign(p):
    b = base64.urlsafe_b64encode(json.dumps(p).encode()).decode()
    return b + "." + hmac.new(SECRET.encode(), b.encode(), "sha256").hexdigest()
def check(t):
    try:
        b, s = t.split(".")
        if not hmac.compare_digest(s, hmac.new(SECRET.encode(), b.encode(), "sha256").hexdigest()): return None
        p = json.loads(base64.urlsafe_b64decode(b)); return p if p["exp"] > time.time() else None
    except Exception: return None
def nfails(c, kind, user): return c.execute("SELECT COUNT(*) FROM events WHERE kind=? AND user=? AND ts>?", (kind, user, time.time() - cfg(c, "lockout_s"))).fetchone()[0]

class H(BaseHTTPRequestHandler):
    admin = False; timeout = 15
    def log_message(self, *a): pass
    def send(self, code, obj, raw=None, ctype="application/json; charset=utf-8", fname=None, csp=None):
        body = raw if raw is not None else json.dumps(obj, ensure_ascii=False).encode()
        self._st = code; self.send_response(code)
        hs = [("Content-Type", ctype), ("Content-Length", len(body)), ("Cache-Control", "no-store"), ("X-Content-Type-Options", "nosniff"), ("X-Frame-Options", "DENY")]
        if fname: hs.append(("Content-Disposition", 'attachment; filename="%s"' % fname))
        if raw is not None: hs.append(("Content-Security-Policy", csp or "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; connect-src 'self'"))
        for k, v in hs: self.send_header(k, str(v))
        self.end_headers(); self.wfile.write(body)
    def body(self):
        n = int(self.headers.get("Content-Length") or 0)
        if n > 262144: return {}
        try: return json.loads(self.rfile.read(n) or b"{}")
        except Exception: return {}
    def do_GET(self): self.route("GET")
    def do_POST(self): self.route("POST")
    def do_PUT(self): self.route("PUT")
    def route(self, m):
        t0 = time.perf_counter(); self._st = 0
        try: self._route(m)
        finally:
            if not self.path.startswith("/admin/metrics"): METRICS.add("adm" if self.admin else "api", time.perf_counter() - t0, self._st)
    def _route(self, m):
        u = urlparse(self.path); self.q = parse_qs(u.query)
        if self.admin and ALLOW and not any(ipaddress.ip_address(self.client_address[0]) in n for n in ALLOW): return self.send(403, {"error": "origem não permitida"})
        try: (self.adm if self.admin else self.api)(m, u.path.rstrip("/"))
        except Exception: self.send(500, {"error": "erro interno"})
    def mtls_ok(self, dev):
        if not CA: return True
        try: return [v for r in self.connection.getpeercert()["subject"] for k, v in r if k == "commonName"] == [dev]
        except Exception: return False

    def docs(self, p):
        root = os.environ.get("M3D_DOCS_DIR") or os.path.join(HERE, "docs"); name = os.path.basename(p[len("/docs"):].strip("/")) or "index.html"; ext = os.path.splitext(name)[1].lower(); f = os.path.join(root, name)
        if ext not in (".html", ".md", ".svg") or not os.path.isfile(f): return self.send(404, {"error": "documentação não encontrada"})
        self.send(200, None, raw=open(f, "rb").read(), ctype={".html": "text/html; charset=utf-8", ".md": "text/markdown; charset=utf-8", ".svg": "image/svg+xml"}[ext], csp="default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data:; font-src data:")

    # ---------- API dos dispositivos ----------
    def api(self, m, p):
        if m == "POST" and p == "/v1/boot/start": return self.boot_start()
        if m == "POST" and p == "/v1/boot/finish": return self.boot_finish()
        if p == "/v1/bundle":
            t = check(self.headers.get("Authorization", "")[7:])
            if not t or "u" not in t: return self.send(401, {"error": "token inválido"})
            c = db()
            try:
                if m == "GET": return self.send(200, {"data": json.loads(c.execute("SELECT data FROM users WHERE name=?", (t["u"],)).fetchone()["data"])})
                if m == "PUT":
                    c.execute("UPDATE users SET data=? WHERE name=?", (json.dumps(self.body().get("data", {})), t["u"])); c.commit(); return self.send(200, {"ok": True})
            finally: c.close()
        if m == "GET" and p.startswith("/v1/webapp/"):
            t = check(self.headers.get("Authorization", "")[7:])
            if not t or "u" not in t: return self.send(401, {"error": "token inválido"})
            i = p.rsplit("/", 1)[1]; c = db()
            try:
                u = c.execute("SELECT apps FROM users WHERE name=?", (t["u"],)).fetchone(); d = c.execute("SELECT kind, revoked FROM devices WHERE id=?", (t.get("d"),)).fetchone()
                if not u or not d or d["revoked"] or i not in json.loads(u["apps"]) or d["kind"] not in catalog(c).get(i, ()) or not HUB.station_ok(c, t["u"], i): return self.send(403, {"error": "app não liberado para esta estação"})
                h = PK.web_html(sys.modules[__name__], c, i)
                return self.send(404, {"error": "app web não encontrado"}) if h is None else self.send(200, {"html": h})
            finally: c.close()
        self.send(404, {"error": "não encontrado"})

    def boot_start(self):
        b = self.body(); user, dev, kind = b.get("user"), b.get("device_id"), b.get("kind")
        try: Ax = int(b["A"], 16)
        except Exception: return self.send(400, {"error": "requisição inválida"})
        if not all(isinstance(x, str) and x for x in (user, dev)) or kind not in KINDS: return self.send(400, {"error": "requisição inválida"})
        c = db()
        try:
            if nfails(c, "login_fail", user) >= cfg(c, "max_fails"):
                log(c, "lockout", user, dev, "excesso de falhas"); return self.send(429, {"error": "conta bloqueada temporariamente"})
            d = c.execute("SELECT revoked FROM devices WHERE id=?", (dev,)).fetchone()
            if d and d["revoked"]:
                log(c, "revoked_boot", user, dev, "dispositivo revogado"); return self.send(403, {"error": "dispositivo revogado"})
            if not self.mtls_ok(dev):
                log(c, "mtls_mismatch", user, dev, "certificado não corresponde ao dispositivo"); return self.send(403, {"error": "certificado inválido para este dispositivo"})
            u = c.execute("SELECT * FROM users WHERE name=?", (user,)).fetchone()
            salt = bytes.fromhex(u["salt"]) if u else hmac.new(SECRET.encode(), user.encode(), "sha256").digest()[:16]  # sem enumeração de usuários
            srv = A.Server(user, salt, int(u["v"], 16) if u else secrets.randbelow(A.N))
            for k in [k for k, x in PEND.items() if x["exp"] < time.time()]: PEND.pop(k, None)
            sid = secrets.token_urlsafe(16)
            PEND[sid] = dict(srv=srv, A=Ax, user=user, dev=dev, kind=kind, ver=str(b.get("version", "")), exp=time.time() + 30, known=bool(u))
            self.send(200, {"sid": sid, "salt": salt.hex(), "B": format(srv.B, "x")})
        finally: c.close()

    def boot_finish(self):
        b = self.body(); p = PEND.pop(b.get("sid"), None)
        if not p or p["exp"] < time.time(): return self.send(401, {"error": "sessão expirada"})
        c = db()
        try:
            try: M2 = p["srv"].verify(p["A"], bytes.fromhex(b.get("M1", "")))
            except Exception: M2 = None
            if not M2 or not p["known"] or not self.mtls_ok(p["dev"]):
                log(c, "login_fail", p["user"], p["dev"], "prova SRP inválida"); return self.send(401, {"error": "credenciais inválidas"})
            c.execute("""INSERT INTO devices(id,kind,user,version,last_boot) VALUES(?,?,?,?,?)
                ON CONFLICT(id) DO UPDATE SET kind=?,user=?,version=?,last_boot=?""",
                (p["dev"], p["kind"], p["user"], p["ver"], time.time(), p["kind"], p["user"], p["ver"], time.time()))
            log(c, "boot_ok", p["user"], p["dev"], p["kind"])
            HUB.sync(c, p["user"]); u = c.execute("SELECT * FROM users WHERE name=?", (p["user"],)).fetchone()
            cat = catalog(c); rows = {r["id"]: r for r in c.execute("SELECT * FROM apps")}; webs = PK.web_ids(c)
            apps = [a for a in json.loads(u["apps"]) if p["kind"] in cat.get(a, ()) and HUB.station_ok(c, p["user"], a)]
            self.send(200, {"M2": M2.hex(), "token": sign({"u": p["user"], "d": p["dev"], "exp": time.time() + cfg(c, "token_ttl")}), "ttl": cfg(c, "token_ttl"),
                            "profile": {"user": p["user"], "kind": p["kind"], "theme": u["theme"], "apps": apps, "app_info": {a: {"name": rows[a]["name"], "icon": rows[a]["icon"], "web": a in webs, "url": None if a in webs else HUB.station_url(c, a)} for a in apps}, "policies": {"offline_cache_h": cfg(c, "offline_cache_h")}}})
        finally: c.close()

    # ---------- Console web / administração ----------
    def adm(self, m, p):
        if m == "GET" and (p == "/docs" or p.startswith("/docs/")): return self.docs(p)
        if m == "GET" and p in ("", "/"):
            return self.send(200, None, raw=open(os.path.join(HERE, "console.html"), "rb").read(), ctype="text/html; charset=utf-8")
        c = db()
        try:
            if m == "POST" and p == "/admin/login":
                b = self.body(); name = str(b.get("user", ""))
                if nfails(c, "admin_fail", name) >= cfg(c, "max_fails"): return self.send(429, {"error": "bloqueado temporariamente"})
                r = c.execute("SELECT * FROM admins WHERE name=?", (name,)).fetchone()
                if r and r["temp_exp"]:      # senha temporária: troca obrigatória no 1º acesso, só pelo túnel SSH
                    if not hmac.compare_digest(scr(str(b.get("password", "")), r["salt"]), r["hash"]): log(c, "admin_fail", name, "", "senha temporária inválida"); return self.send(401, {"error": "credenciais ou código 2FA inválidos"})
                    if r["temp_exp"] < time.time(): log(c, "admin_fail", name, "", "senha temporária vencida"); return self.send(401, {"error": "a senha temporária venceu; gere outra na VPS"})
                    if self.headers.get("X-Forwarded-For") or self.headers.get("X-Real-IP"): log(c, "admin_fail", name, "", "senha temporária fora do túnel"); return self.send(403, {"error": "o primeiro acesso com senha temporária só funciona pelo túnel SSH (https://localhost:PORTA)"})
                    sec = A.new_secret(); log(c, "admin_first_step", name, "", "senha temporária aceita")
                    return self.send(200, {"first": True, "setup": sign({"f": name, "sec": sec, "exp": time.time() + 900}), "totp": sec, "otpauth": f"otpauth://totp/OS.m3d.pro:{name}?secret={sec}&issuer=OS.m3d.pro"})
                ok = bool(r) and hmac.compare_digest(scr(str(b.get("password", "")), r["salt"]), r["hash"]) and A.check_totp(r["totp"], b.get("otp", ""))
                if not ok: log(c, "admin_fail", name, "", "senha ou código 2FA inválido"); return self.send(401, {"error": "credenciais ou código 2FA inválidos"})
                log(c, "admin_login", name, "", "ok"); return self.send(200, {"session": sign({"a": name, "exp": time.time() + cfg(c, "session_s")})})
            if m == "POST" and p == "/admin/first-link":      # link secreto de primeiro acesso: o servidor guarda só o SHA-256
                if nfails(c, "admin_fail", "link") >= 20: return self.send(429, {"error": "bloqueado temporariamente"})
                hh = hashlib.sha256(str(self.body().get("t", "")).encode()).hexdigest(); lk = c.execute("SELECT * FROM admin_links WHERE hash=?", (hh,)).fetchone()
                if not lk or lk["used"] or lk["exp"] < time.time(): log(c, "admin_fail", "link", "", "link de primeiro acesso inválido"); return self.send(401, {"error": "este link já foi usado ou venceu; peça outro"})
                sec = A.new_secret(); log(c, "admin_first_step", lk["name"], "", "link de primeiro acesso aberto")
                return self.send(200, {"first": True, "setup": sign({"f": lk["name"], "sec": sec, "lk": hh, "exp": time.time() + 900}), "totp": sec, "otpauth": f"otpauth://totp/OS.m3d.pro:{lk['name']}?secret={sec}&issuer=OS.m3d.pro", "user": lk["name"]})
            if m == "POST" and p == "/admin/first-access":
                b = self.body(); t = check(str(b.get("setup", ""))); pw = str(b.get("password", ""))
                r = c.execute("SELECT * FROM admins WHERE name=?", (t.get("f", ""),)).fetchone() if t and "f" in t else None
                lk = c.execute("SELECT * FROM admin_links WHERE hash=? AND name=? AND used=0 AND exp>?", (t["lk"], t["f"], time.time())).fetchone() if t and t.get("lk") else None
                if t and t.get("lk"):
                    if not r or not lk: return self.send(401, {"error": "este link já foi usado ou venceu; peça outro"})
                else:
                    if not r or not r["temp_exp"] or r["temp_exp"] < time.time(): return self.send(401, {"error": "primeiro acesso expirado; entre de novo"})
                    if self.headers.get("X-Forwarded-For") or self.headers.get("X-Real-IP"): return self.send(403, {"error": "use o túnel SSH"})
                if len(pw) < 12 or hmac.compare_digest(scr(pw, r["salt"]), r["hash"]): return self.send(400, {"error": "a nova senha precisa ter 12 caracteres ou mais e ser diferente da temporária"})
                if not A.check_totp(t["sec"], b.get("otp", "")): return self.send(400, {"error": "código 2FA incorreto; confira o aplicativo"})
                salt = os.urandom(16); c.execute("UPDATE admins SET salt=?, hash=?, totp=?, temp_exp=0 WHERE name=?", (salt, scr(pw, salt), t["sec"], r["name"])); c.execute("UPDATE admin_links SET used=? WHERE name=?", (time.time(), r["name"])); c.commit()
                log(c, "admin_password_set", r["name"], "", "senha definitiva e 2FA configurados"); return self.send(200, {"session": sign({"a": r["name"], "exp": time.time() + cfg(c, "session_s")})})
            t = check(self.headers.get("Authorization", "")[7:])
            if not t or "a" not in t: return self.send(401, {"error": "não autorizado"})
            parts, now = p.strip("/").split("/"), time.time()
            if m == "GET" and p == "/admin/summary":
                return self.send(200, {"dispositivos_ativos_24h": c.execute("SELECT COUNT(*) FROM devices WHERE revoked=0 AND last_boot>?", (now - 86400,)).fetchone()[0],
                    "usuarios": c.execute("SELECT COUNT(*) FROM users").fetchone()[0],
                    "alertas_24h": c.execute("SELECT COUNT(*) FROM events WHERE kind IN ('login_fail','lockout','revoked_boot','admin_fail','mtls_mismatch') AND ts>?", (now - 86400,)).fetchone()[0]})
            if m == "GET" and p == "/admin/devices": return self.send(200, [dict(r) for r in c.execute("SELECT * FROM devices ORDER BY last_boot DESC")])
            if m == "GET" and p == "/admin/users": return self.send(200, [{"name": r["name"], "apps": json.loads(r["apps"]), "theme": r["theme"]} for r in c.execute("SELECT * FROM users")])
            if m == "GET" and p == "/admin/catalog": return self.send(200, {k: list(v) for k, v in catalog(c).items()})
            if m == "GET" and p == "/admin/events":
                ks = [k for k in ("kind", "user", "device") if self.q.get(k)]
                return self.send(200, [dict(r) for r in c.execute("SELECT * FROM events" + (" WHERE " + " AND ".join(k + "=?" for k in ks) if ks else "") + " ORDER BY ts DESC LIMIT ?", [self.q[k][0] for k in ks] + [min(int(self.q.get("limit", ["50"])[0]), 500)])])
            if m == "GET" and p == "/admin/report":
                return self.send(200, {"incidentes_24h": [dict(r) for r in c.execute("SELECT kind,user,COUNT(*) n FROM events WHERE ts>? AND kind IN ('login_fail','lockout','revoked_boot','admin_fail','mtls_mismatch') GROUP BY kind,user ORDER BY n DESC", (now - 86400,))],
                    "dispositivos_parados_7d": [dict(r) for r in c.execute("SELECT id,user,last_boot FROM devices WHERE revoked=0 AND last_boot<?", (now - 7 * 86400,))]})
            if m == "POST" and p == "/admin/users":
                b = self.body()
                if not b.get("name") or len(b.get("password", "")) < 8: return self.send(400, {"error": "nome e senha (mín. 8) obrigatórios"})
                set_user(c, b["name"], b["password"], [a for a in b.get("apps", []) if a in catalog(c)]); log(c, "user_set", b["name"], "", t["a"]); return self.send(200, {"ok": True})
            if m == "POST" and len(parts) == 4 and parts[:2] == ["admin", "users"] and parts[3] == "apps":
                apps = [a for a in self.body().get("apps", []) if a in catalog(c)]; set_user(c, parts[2], apps=apps)
                log(c, "apps_set", parts[2], "", ",".join(apps)); return self.send(200, {"apps": apps})
            if m == "POST" and len(parts) == 4 and parts[:2] == ["admin", "devices"] and parts[3] == "revoke":
                c.execute("UPDATE devices SET revoked=1 WHERE id=?", (parts[2],)); c.commit(); log(c, "device_revoked", "", parts[2], t["a"]); return self.send(200, {"ok": True})
            if X.handle(self, c, m, p, parts, t, sys.modules[__name__]): return
            self.send(404, {"error": "não encontrado"})
        finally: c.close()

class Srv(ThreadingHTTPServer):
    def handle_error(self, *a): pass

def serve(port, admin):
    s = Srv((os.environ.get("M3D_ADMIN_BIND" if admin else "M3D_API_BIND", "0.0.0.0"), port), type("A" if admin else "B", (H,), {"admin": admin}))
    if CERT and KEY:
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER); ctx.minimum_version = ssl.TLSVersion.TLSv1_3; ctx.load_cert_chain(CERT, KEY)
        if CA and not admin: ctx.load_verify_locations(CA); ctx.verify_mode = ssl.CERT_REQUIRED
        s.socket = ctx.wrap_socket(s.socket, server_side=True, do_handshake_on_connect=False)
    threading.Thread(target=s.serve_forever, daemon=True).start()

if __name__ == "__main__":
    init(); c = db()
    if "--init-admin" in sys.argv:
        name = sys.argv[sys.argv.index("--init-admin") + 1]; pw = os.environ.get("M3D_ADMIN_PASSWORD") or secrets.token_urlsafe(14)
        sec, salt = os.environ.get("M3D_ADMIN_TOTP") or A.new_secret(), os.urandom(16)
        c.execute("INSERT OR REPLACE INTO admins(name,salt,hash,totp,temp_exp) VALUES(?,?,?,?,0)", (name, salt, scr(pw, salt), sec)); c.commit()
        print(f"admin: {name}\nsenha: {pw}\n2FA (TOTP base32): {sec}\notpauth://totp/OS.m3d.pro:{name}?secret={sec}&issuer=OS.m3d.pro"); sys.exit()
    if "--temp-admin" in sys.argv:      # senha temporária (M3D_ADMIN_PASSWORD), válida por M3D_TEMP_HORAS (48); troca e 2FA obrigatórios no 1º acesso
        name = sys.argv[sys.argv.index("--temp-admin") + 1]; pw = "" if "--sem-senha" in sys.argv else os.environ.get("M3D_ADMIN_PASSWORD") or sys.exit("defina M3D_ADMIN_PASSWORD ou use --sem-senha")
        h = float(os.environ.get("M3D_TEMP_HORAS", "48")); salt = os.urandom(16); old = c.execute("SELECT totp FROM admins WHERE name=?", (name,)).fetchone()
        c.execute("INSERT OR REPLACE INTO admins(name,salt,hash,totp,temp_exp) VALUES(?,?,?,?,?)", (name, salt, scr(pw, salt), old[0] if old else A.new_secret(), time.time() + h * 3600)); c.commit()
        log(c, "admin_temp_password", name, "", f"{'sem senha, ' if not pw else ''}válida por {h:g} h"); print(f"{'entrada sem senha' if not pw else 'senha temporária'} de {name} válida por {h:g} h; no 1º acesso, troca e 2FA obrigatórios (só pelo túnel SSH)"); sys.exit()
    if "--link-admin" in sys.argv:      # --link-admin NOME SHA256_DO_TOKEN: link de uso único (M3D_TEMP_HORAS, padrão 24 h)
        i = sys.argv.index("--link-admin"); name, hh = sys.argv[i + 1], sys.argv[i + 2].lower()
        if not re.fullmatch(r"[0-9a-f]{64}", hh): sys.exit("informe o SHA-256 do token (64 caracteres hexadecimais)")
        h = float(os.environ.get("M3D_TEMP_HORAS", "24")); salt = os.urandom(16)
        if not c.execute("SELECT 1 FROM admins WHERE name=?", (name,)).fetchone(): c.execute("INSERT INTO admins(name,salt,hash,totp,temp_exp) VALUES(?,?,?,?,0)", (name, salt, scr(secrets.token_urlsafe(32), salt), A.new_secret()))
        c.execute("INSERT OR REPLACE INTO admin_links VALUES(?,?,?,0)", (hh, name, time.time() + h * 3600)); c.commit(); log(c, "admin_link", name, "", f"válido por {h:g} h")
        print(f"link de primeiro acesso de {name} válido por {h:g} h"); sys.exit()
    if "--demo" in sys.argv:
        for n, ap in (("ana", ["agenda", "chat", "mapa", "estoque"]), ("bruno", ["os", "rede", "tickets", "cofre", "metricas", "chat"]), ("carla", ["agenda", "chat"])):
            set_user(c, n, "demo1234", ap)
    c.close()
    if not (CERT and KEY): print("AVISO: sem TLS - apenas desenvolvimento")
    if not CA: print("AVISO: sem M3D_CA - mTLS desativado")
    HUB.start(sys.modules[__name__])
    try: PK.resume(sys.modules[__name__])
    except Exception as e: print("aviso: retomada de apps falhou:", e)
    serve(API_PORT, False); serve(ADMIN_PORT, True); print(f"API :{API_PORT} | Console :{ADMIN_PORT}")
    try:
        while True: time.sleep(3600)
    except KeyboardInterrupt: pass
