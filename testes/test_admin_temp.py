#!/usr/bin/env python3
"""Senha temporária do console: troca e 2FA obrigatórios no 1º acesso, só pelo túnel SSH."""
import json, os, shutil, sqlite3, subprocess, sys, tempfile, time, http.client
R = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); C = os.path.join(R, "m3d-os", "componentes"); sys.path.insert(0, C); sys.dont_write_bytecode = True
import m3d_auth as A
T = tempfile.mkdtemp(); env = {**os.environ, "M3D_DB": T + "/m3d.db", "M3D_SECRET": "x" * 40, "M3D_API_PORT": "18600", "M3D_ADMIN_PORT": "18643", "M3D_HUB_PORT": "18690", "M3D_HUB_API_PORT": "18691", "PYTHONDONTWRITEBYTECODE": "1"}; n = 0
def ok(c, m):
    global n
    if not c: raise SystemExit("✖ " + m)
    n += 1; print("✔", m)
def post(p, b, proxy=False):
    x = http.client.HTTPConnection("127.0.0.1", 18643, timeout=20); x.request("POST", p, json.dumps(b), {"Content-Type": "application/json", **({"X-Forwarded-For": "203.0.113.9", "X-Real-IP": "203.0.113.9"} if proxy else {})}); r = x.getresponse(); return r.status, json.loads(r.read() or b"{}")
run = lambda *a, **e: subprocess.run([sys.executable, C + "/m3d_server.py", *a], env={**env, **e}, cwd=T, capture_output=True, text=True)
srv = None
try:
    run("--init-admin", "admin"); r = run("--temp-admin", "admin", M3D_ADMIN_PASSWORD="arcano"); ok("48 h" in r.stdout, "senha temporária criada pela linha de comando")
    srv = subprocess.Popen([sys.executable, C + "/m3d_server.py"], env=env, cwd=T, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(60):
        try: post("/admin/login", {}); break
        except OSError: time.sleep(.2)
    ok(post("/admin/login", {"user": "admin", "password": "arcano"}, True)[0] == 403, "pela internet (nginx) a senha temporária é recusada")
    ok(post("/admin/login", {"user": "admin", "password": "errada"})[0] == 401, "senha errada recusada")
    s, j = post("/admin/login", {"user": "admin", "password": "arcano"}); ok(s == 200 and j["first"] and "session" not in j, "pelo túnel, entra só no passo de troca")
    ok(post("/admin/login", {"user": "admin", "password": "arcano", "otp": "000000"})[1].get("first"), "senha temporária não dá sessão de administrador")
    ok(post("/admin/first-access", {"setup": j["setup"], "password": "arcano", "otp": A.totp(j["totp"])})[0] == 400, "nova senha igual ou curta recusada")
    ok(post("/admin/first-access", {"setup": j["setup"], "password": "frase longa e nova 7", "otp": "123456"})[0] == 400, "código 2FA errado recusado")
    s, k = post("/admin/first-access", {"setup": j["setup"], "password": "frase longa e nova 7", "otp": A.totp(j["totp"])}); ok(s == 200 and k["session"], "senha definitiva e 2FA salvos; entra no console")
    ok(post("/admin/login", {"user": "admin", "password": "arcano"})[0] == 401 and post("/admin/first-access", {"setup": j["setup"], "password": "outra frase longa 8", "otp": A.totp(j["totp"])})[0] == 401, "senha temporária e link de troca deixam de valer")
    time.sleep(1); ok(post("/admin/login", {"user": "admin", "password": "frase longa e nova 7", "otp": A.totp(j["totp"])}, True)[0] == 200, "login normal com a senha nova e 2FA, inclusive pela internet")
    run("--temp-admin", "admin", M3D_ADMIN_PASSWORD="arcano", M3D_TEMP_HORAS="-1"); ok(post("/admin/login", {"user": "admin", "password": "arcano"})[0] == 401, "senha temporária vencida não entra")
    run("--temp-admin", "root@m3d.pro", "--sem-senha"); ok(post("/admin/login", {"user": "root@m3d.pro", "password": ""}, True)[0] == 403, "sem senha, pela internet, é recusado")
    s, j = post("/admin/login", {"user": "root@m3d.pro", "password": ""}); ok(s == 200 and j["first"], "root@m3d.pro entra sem senha pelo túnel, só no passo de troca")
    ok(post("/admin/first-access", {"setup": j["setup"], "password": "", "otp": A.totp(j["totp"])})[0] == 400, "senha definitiva vazia recusada")
    s, k = post("/admin/first-access", {"setup": j["setup"], "password": "frase longa do root 9", "otp": A.totp(j["totp"])}); ok(s == 200 and post("/admin/login", {"user": "root@m3d.pro", "password": ""})[0] == 401, "depois da troca, entrar sem senha deixa de funcionar")
    import hashlib as _h, secrets as _s
    tok = _s.token_urlsafe(32); run("--link-admin", "root@m3d.pro", _h.sha256(tok.encode()).hexdigest())
    ok(post("/admin/first-link", {"t": "x" * 43}, True)[0] == 401, "link falso recusado")
    s, j = post("/admin/first-link", {"t": tok}, True); ok(s == 200 and j["first"] and j["user"] == "root@m3d.pro", "link de primeiro acesso funciona pela internet, sem senha")
    s, k = post("/admin/first-access", {"setup": j["setup"], "password": "senha nova do link 10", "otp": A.totp(j["totp"])}, True); ok(s == 200 and k["session"], "pelo link, cria a senha e entra")
    ok(post("/admin/first-link", {"t": tok}, True)[0] == 401 and post("/admin/first-access", {"setup": j["setup"], "password": "outra senha nova 11", "otp": A.totp(j["totp"])}, True)[0] == 401, "o link só funciona uma vez")
    tok2 = _s.token_urlsafe(32); run("--link-admin", "root@m3d.pro", _h.sha256(tok2.encode()).hexdigest(), M3D_TEMP_HORAS="-1"); ok(post("/admin/first-link", {"t": tok2}, True)[0] == 401, "link vencido recusado")
    print(f"\n{n} verificações passaram")
finally:
    if srv: srv.terminate(); srv.wait()
    shutil.rmtree(T, ignore_errors=True)
