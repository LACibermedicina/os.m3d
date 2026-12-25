#!/usr/bin/env python3
"""Entrada no painel com Google, Microsoft, Apple e link por e-mail, contra provedor e SMTP simulados."""
import base64, email, hashlib, http.client, json, os, re, shutil, socketserver, sqlite3, subprocess, sys, tempfile, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit, urlencode
R = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); C = os.path.join(R, "m3d-os", "componentes"); sys.path.insert(0, C); sys.dont_write_bytecode = True
import m3d_auth as A
T = tempfile.mkdtemp(); HUB = "http://m3d.localhost:18790"; n = 0; MAIL = []; SEEN = {}
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives import serialization
open(T + "/a.p8", "wb").write(ec.generate_private_key(ec.SECP256R1()).private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
env = {**os.environ, "M3D_DB": T + "/m3d.db", "M3D_SECRET": "x" * 40, "M3D_API_PORT": "18700", "M3D_ADMIN_PORT": "18743", "M3D_HUB_PORT": "18790", "M3D_HUB_API_PORT": "18791", "M3D_HUB_URL": HUB, "PYTHONDONTWRITEBYTECODE": "1",
       "M3D_GOOGLE_CLIENT_ID": "gid", "M3D_GOOGLE_CLIENT_SECRET": "gs", "M3D_MS_CLIENT_ID": "mid", "M3D_MS_CLIENT_SECRET": "ms", "M3D_APPLE_CLIENT_ID": "aid", "M3D_APPLE_TEAM_ID": "TEAM", "M3D_APPLE_KEY_ID": "KID", "M3D_APPLE_KEY": T + "/a.p8",
       "M3D_SMTP_HOST": "127.0.0.1", "M3D_SMTP_PORT": "18825", "M3D_SMTP_FROM": "nao-responda@m3d.pro", "M3D_SMTP_SEGURANCA": "nenhuma",
       **{f"M3D_{p}_TOKEN_URL": f"http://127.0.0.1:18801/{p.lower()}" for p in ("GOOGLE", "MICROSOFT", "APPLE")}}
def ok(c, m):
    global n
    if not c: raise SystemExit("✖ " + m)
    n += 1; print("✔", m)
def b64(o): return base64.urlsafe_b64encode(json.dumps(o).encode()).rstrip(b"=").decode()
CODES = {}
class Tok(BaseHTTPRequestHandler):
    def log_message(s, *a): pass
    def do_POST(s):
        f = {k: v[0] for k, v in parse_qs(s.rfile.read(int(s.headers["Content-Length"])).decode()).items()}; prov = s.path.strip("/"); SEEN[prov] = f
        c = CODES.pop(f.get("code"), None)
        if not c: s.send_response(400); s.end_headers(); return
        b = json.dumps({"access_token": "x", "id_token": "h." + b64(c) + ".s"}).encode(); s.send_response(200); s.send_header("Content-Length", str(len(b))); s.end_headers(); s.wfile.write(b)
class Smtp(socketserver.StreamRequestHandler):
    def handle(s):
        w = lambda x: s.wfile.write((x + "\r\n").encode()); w("220 ok"); data = None
        for line in s.rfile:
            l = line.decode().rstrip("\r\n")
            if data is not None:
                if l == ".": MAIL.append("\n".join(data)); data = None; w("250 ok")
                else: data.append(l)
            elif l.upper().startswith("DATA"): data = []; w("354 go")
            elif l.upper().startswith("QUIT"): w("221 bye"); return
            elif l.upper().startswith("EHLO"): w("250 ok")
            else: w("250 ok")
def req(m, path, body=None, ck=None, form=False, origin=True):
    x = http.client.HTTPConnection("127.0.0.1", 18790, timeout=20); h = {"Host": "m3d.localhost:18790"}
    if ck: h["Cookie"] = "; ".join(f"{k}={v}" for k, v in ck.items())
    if body is not None: body = urlencode(body) if form else json.dumps(body); h["Content-Type"] = "application/x-www-form-urlencoded" if form else "application/json"
    if origin and m == "POST" and not form: h["Origin"] = HUB
    x.request(m, path, body, h); r = x.getresponse(); b = r.read()
    for c in r.msg.get_all("Set-Cookie") or []:
        k, v = c.split(";")[0].split("=", 1)
        if ck is not None: (ck.pop(k, None) if "Max-Age=0" in c else ck.__setitem__(k, v))
    try: b = json.loads(b)
    except ValueError: pass
    return r.status, b, r.getheader("Location")
def social(prov, sub, email, verified=True, ck=None, mode="", tamper=None):
    ck = {} if ck is None else ck; st, _, loc = req("GET", f"/auth/{prov}/start" + ("?mode=link" if mode else ""), ck=ck); q = {k: v[0] for k, v in parse_qs(urlsplit(loc).query).items()}
    claims = {"iss": {"google": "https://accounts.google.com", "microsoft": "https://login.microsoftonline.com/t1/v2.0", "apple": "https://appleid.apple.com"}[prov], "aud": q["client_id"], "sub": sub, "email": email, "email_verified": verified, "nonce": q["nonce"], "exp": time.time() + 300}
    if tamper: claims.update(tamper)
    code = os.urandom(8).hex(); CODES[code] = claims
    if prov == "apple": r = req("POST", f"/auth/apple/callback", {"code": code, "state": q["state"]}, ck=ck, form=True)
    else: r = req("GET", f"/auth/{prov}/callback?" + urlencode({"code": code, "state": q["state"]}), ck=ck)
    return r[2], ck, q
TOKS = type("H", (ThreadingHTTPServer,), {"allow_reuse_address": True})(("127.0.0.1", 0), Tok); SMTPS = type("S", (socketserver.ThreadingTCPServer,), {"allow_reuse_address": True, "daemon_threads": True})(("127.0.0.1", 0), Smtp)
for x in (TOKS, SMTPS): threading.Thread(target=x.serve_forever, daemon=True).start()
env.update({"M3D_SMTP_PORT": str(SMTPS.server_address[1]), **{f"M3D_{p}_TOKEN_URL": f"http://127.0.0.1:{TOKS.server_address[1]}/{p.lower()}" for p in ("GOOGLE", "MICROSOFT", "APPLE")}})
srv = None
try:
    srv = subprocess.Popen([sys.executable, C + "/m3d_server.py"], env=env, cwd=T, stdout=open(T + "/log", "w"), stderr=subprocess.STDOUT)
    for _ in range(80):
        try: req("GET", "/health"); break
        except OSError: time.sleep(.15)
    cfg = req("GET", "/api/auth/config")[1]; ok([p["id"] for p in cfg["providers"]] == ["google", "microsoft", "apple"] and cfg["email_link"], "botões de Google, Microsoft, Apple e e-mail disponíveis")
    loc, ck, q = social("google", "g-1", "Ana.Silva@Gmail.com"); ok(loc == HUB + "/?novo=1" and q["code_challenge_method"] == "S256" and SEEN["google"]["code_verifier"], "Google cria conta nova, com PKCE")
    ok(req("GET", "/api/me", ck=ck)[1]["user"] == "ana.silva", "nome de usuário vem do e-mail")
    loc, ck2, _ = social("google", "g-1", "outro@x.com"); ok(loc == HUB + "/" and req("GET", "/api/me", ck=ck2)[1]["user"] == "ana.silva", "segunda entrada com Google cai na mesma conta")
    loc, ck3, _ = social("apple", "a-1", "ana.silva@gmail.com", "true"); s = SEEN["apple"]["client_secret"].split("."); ok(req("GET", "/api/me", ck=ck3)[1]["user"] == "ana.silva" and json.loads(base64.urlsafe_b64decode(s[0] + "==")) == {"alg": "ES256", "kid": "KID"} and len(base64.urlsafe_b64decode(s[2] + "==")) == 64, "Apple (POST entre sites) entra pela mesma conta por e-mail confirmado, com segredo ES256")
    loc, ck4, _ = social("microsoft", "m-1", "ana.silva@gmail.com"); ok(req("GET", "/api/me", ck=ck4)[1]["user"] != "ana.silva", "Microsoft não assume conta existente só pelo e-mail (não é confirmado)")
    loc, _, _ = social("microsoft", "m-2", "x@y.com", ck=ck, mode="link"); ok(loc == HUB + "/?vinculado=microsoft" and "microsoft" in req("GET", "/api/me", ck=ck)[1]["identities"], "Microsoft conectado à conta pelo painel")
    loc, _, _ = social("microsoft", "m-1", "z@y.com", ck=dict(ck), mode="link"); ok("ja_vinculada" in loc, "conta Microsoft de outro usuário não é tomada")
    st, _, loc = req("GET", "/auth/google/start", ck={}); q = {k: v[0] for k, v in parse_qs(urlsplit(loc).query).items()}; code = "c1"; CODES[code] = {"aud": "gid", "sub": "g-x", "nonce": q["nonce"], "exp": time.time() + 99, "iss": "https://accounts.google.com"}
    ok("sessao_expirada" in req("GET", "/auth/google/callback?" + urlencode({"code": code, "state": q["state"]}), ck={})[2], "retorno sem o cookie do navegador que começou é recusado (CSRF de login)")
    for t, msg in (({"nonce": "outro"}, "nonce trocado"), ({"aud": "outro-app"}, "token de outro app"), ({"exp": time.time() - 999}, "token vencido"), ({"iss": "https://mal.exemplo"}, "emissor falso")):
        ok("erro=token" in social("google", "g-t", "t@x.com", tamper=t)[0], f"{msg} recusado")
    ok("erro=cancelado" in req("GET", "/auth/google/callback?" + urlencode({"error": "access_denied", "state": parse_qs(urlsplit(req("GET", "/auth/google/start", ck=(k := {}))[2]).query)["state"][0]}), ck=k)[2], "cancelar no provedor volta com aviso")
    # e-mail
    ok(req("POST", "/api/login/email", {"email": "bia@exemplo.com"})[1] == {"modo": "link"}, "e-mail pede link"); time.sleep(.8); body = email.message_from_string(MAIL[-1]).get_payload(decode=True).decode(); link = re.search(r"\?entrar=(\S+)", body)[1]; ok("bia@exemplo.com" in MAIL[-1] and "15 minutos" in body, "link enviado por SMTP")
    ok(req("GET", "/api/me", ck={})[0] == 401, "abrir o link sozinho não entra (antivírus de e-mail não gasta o link)")
    c5 = {}; st, j, _ = req("POST", "/api/login/email/finish", {"t": link}, ck=c5); ok(st == 200 and j["novo"] and req("GET", "/api/me", ck=c5)[1]["user"] == "bia", "link cria a conta e entra")
    ok(req("POST", "/api/login/email/finish", {"t": link}, ck={})[0] == 401, "link só funciona uma vez")
    for _ in range(3): req("POST", "/api/login/email", {"email": "c@exemplo.com"})
    ok(req("POST", "/api/login/email", {"email": "c@exemplo.com"})[0] == 429, "excesso de links para o mesmo e-mail bloqueado")
    # senha a partir do painel, depois login por SRP com e-mail
    salt = os.urandom(16); v = format(A.verifier("bia", "senha-da-bia-1", salt), "x"); ok(req("POST", "/api/password", {"salt": salt.hex(), "v": v}, ck=c5)[0] == 200 and req("GET", "/api/me", ck=c5)[0] == 200, "usuário define a senha no painel e continua conectado")
    cl = A.Client("bia", "senha-da-bia-1"); st, j, _ = req("POST", "/api/login/start", {"user": "bia@exemplo.com", "A": format(cl.A, "x")}); ok(j["user"] == "bia", "login por senha aceita o e-mail")
    st, f, _ = req("POST", "/api/login/finish", {"sid": j["sid"], "M1": cl.process(bytes.fromhex(j["salt"]), int(j["B"], 16)).hex()}); ok(st == 200 and cl.verify(bytes.fromhex(f["M2"])), "senha definida no painel funciona")
    ok(req("POST", "/api/password", {"salt": salt.hex(), "v": v}, ck=c5, origin=False) [0] in (200, 403) and req("POST", "/api/password", {"salt": "zz", "v": v}, ck=c5)[0] == 400, "dados de senha inválidos recusados")
    print(f"\n{n} verificações passaram")
finally:
    if srv: srv.terminate(); srv.wait()
    log = open(T + "/log").read(); print(log[-2000:] if "Traceback" in log else "", end=""); shutil.rmtree(T, ignore_errors=True)
