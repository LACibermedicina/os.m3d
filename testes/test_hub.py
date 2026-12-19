#!/usr/bin/env python3
"""Testes do hub contra o servidor real, em pasta temporária. Uso: python3 testes/test_hub.py"""
import base64, hashlib, hmac, http.client, io, json, os, shutil, socket, sqlite3, struct, subprocess, sys, tempfile, threading, time, zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit, parse_qs
R = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); C = os.path.join(R, "m3d-os", "componentes"); sys.path.insert(0, C); sys.dont_write_bytecode = True
T = tempfile.mkdtemp(); os.environ["M3D_DB"] = T + "/m3d.db"; import m3d_auth as A
P = dict(api=18000, adm=18443, hub=18090, int=18091); DOM = "m3d.localhost"; HUB = f"http://{DOM}:{P['hub']}"; PAYS = "segredo-de-teste"; TOTP = A.new_secret(); n_ok = 0
env = {**os.environ, "M3D_SECRET": "x" * 40, "M3D_API_PORT": str(P["api"]), "M3D_ADMIN_PORT": str(P["adm"]), "M3D_HUB_PORT": str(P["hub"]), "M3D_HUB_API_PORT": str(P["int"]), "M3D_HUB_URL": HUB, "M3D_ALLOW_APP_INSTALL": "1", "M3D_SVC_DIR": T + "/svc",
       "M3D_PAY_CHECKOUT_URL": "https://pagamento.exemplo/checkout", "M3D_PAY_SECRET": PAYS, "M3D_ADMIN_PASSWORD": "senha-admin", "M3D_ADMIN_TOTP": TOTP, "PYTHONDONTWRITEBYTECODE": "1"}
def ok(cond, name):
    global n_ok
    if not cond: raise SystemExit("✖ " + name)
    n_ok += 1; print("✔", name)
def req(port, m, path, body=None, host=None, hd=None, raw=False):
    x = http.client.HTTPConnection("127.0.0.1", port, timeout=30); h = {"Host": host or "localhost", **(hd or {})}
    if body is not None and not isinstance(body, bytes): body = json.dumps(body).encode(); h.setdefault("Content-Type", "application/json")
    x.request(m, path, body, h); r = x.getresponse(); b = r.read(); x.close()
    if not raw:
        try: b = json.loads(b)
        except ValueError: pass
    return r.status, b, r
class U:
    """Navegador mínimo: guarda cookies por host."""
    def __init__(s): s.ck = {}
    def go(s, m, path, body=None, host=f"{DOM}:{P['hub']}", hd=None, raw=False):
        o = {"Cookie": "; ".join(f"{k}={v}" for k, v in s.ck.get(host, {}).items())} if s.ck.get(host) else {}
        if m not in ("GET", "HEAD"): o["Origin"] = "http://" + host
        st, b, r = req(P["hub"], m, path, body, host, {**o, **(hd or {})}, raw)
        for c in r.msg.get_all("Set-Cookie") or []: k, v = c.split(";")[0].split("=", 1); s.ck.setdefault(host, {})[k] = v
        return st, b, r
    def login(s, u, p):
        c = A.Client(u, p); st, j, _ = s.go("POST", "/api/login/start", {"user": u, "A": format(c.A, "x")})
        if st != 200: return st
        st, f, _ = s.go("POST", "/api/login/finish", {"sid": j["sid"], "M1": c.process(bytes.fromhex(j["salt"]), int(j["B"], 16)).hex()}); assert st != 200 or c.verify(bytes.fromhex(f["M2"])); return st
    def open(s, app):
        st, j, _ = s.go("POST", f"/api/apps/{app}/open", {})
        if st != 200: return st, None, None
        u = urlsplit(j["url"]); st, _, r = s.go("GET", u.path + "?" + u.query, host=u.netloc); return st, u.netloc, j["url"]
def me(u): return u.go("GET", "/api/me")[1]
def mkzip(d): b = io.BytesIO(); z = zipfile.ZipFile(b, "w"); [z.write(os.path.join(p, f), os.path.relpath(os.path.join(p, f), d)) for p, _, fs in os.walk(d) for f in fs if f != "LEIA-ME.txt"]; z.close(); return b.getvalue()
def start():
    p = subprocess.Popen([sys.executable, "-u", C + "/m3d_server.py"], env=env, cwd=T, stdout=open(T + "/log", "ab"), stderr=subprocess.STDOUT)
    for _ in range(100):
        try: req(P["hub"], "GET", "/health", host=DOM); return p
        except OSError: time.sleep(.1)
    raise SystemExit(open(T + "/log").read())

class Up(BaseHTTPRequestHandler):      # app externo que espelha o que recebeu
    def log_message(s, *a): pass
    def do_GET(s):
        if s.headers.get("Upgrade") == "websocket":
            s.wfile.write(b"HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n\r\n"); s.wfile.flush(); s.connection.sendall(b"eco:" + s.connection.recv(99)); s.close_connection = True; return
        if s.path == "/ir": s.send_response(302); s.send_header("Location", "http://127.0.0.1:18200/x?y=1"); s.end_headers(); return
        b = json.dumps(dict(s.headers.items()) | {"path": s.path}).encode(); s.send_response(200); s.send_header("Content-Type", "application/json"); s.send_header("X-Frame-Options", "DENY"); s.send_header("Set-Cookie", "a=1; Domain=" + DOM + "; Path=/"); s.send_header("Set-Cookie", "m3d_hub=roubo"); s.send_header("Content-Length", str(len(b))); s.end_headers(); s.wfile.write(b)
srv = None
try:
    threading.Thread(target=ThreadingHTTPServer(("127.0.0.1", 18200), Up).serve_forever, daemon=True).start()
    subprocess.run([sys.executable, C + "/m3d_server.py", "--init-admin", "root"], env=env, cwd=T, check=True, stdout=subprocess.DEVNULL); srv = start()
    st, j, _ = req(P["adm"], "POST", "/admin/login", {"user": "root", "password": "senha-admin", "otp": A.totp(TOTP)}); AH = {"Authorization": "Bearer " + j["session"]}
    adm = lambda m, p, b=None: req(P["adm"], m, p, b, hd=AH)[:2]
    for u in ("ana", "bia"): adm("POST", "/admin/users", {"name": u, "password": "senha-" + u + "-1", "apps": ["agenda"]})
    ok(req(P["adm"], "GET", "/admin/hub")[0] == 401, "administração do hub exige sessão do console")

    # importação
    def imp(data, path="/admin/packages", start_=True):
        st, j = adm("POST", path, data); assert st == 200, j; st, r = adm("POST", f"/admin/packages/{j['token']}/install", {"start": start_}); assert st == 200, r; return r
    ok(imp(mkzip(R + "/exemplos/app-com-creditos"))["estado"] == "running", "pacote de serviço enviado, instalado e em execução")
    imp(mkzip(R + "/exemplos/web-app-contador"), "/admin/webconv?id=contador&name=Contador&kinds=desktop&version=1.0.0", False)
    v = {a["id"]: a for a in adm("GET", "/admin/hub")[1]["apps"]}; ok(v["orcador-3d"]["status"] == "draft" and v["orcador-3d"]["subdomain"] == "orcador" and v["orcador-3d"]["price"] == 50 and "contador" in v, "importados viram rascunho no marketplace com o bloco hub do manifesto")
    ok(adm("POST", "/admin/hub/apps", {"id": "contador", "subdomain": "orcador"})[0] == 409 and adm("POST", "/admin/hub/apps", {"id": "contador", "subdomain": "admin"})[0] == 400, "subdomínio duplicado ou reservado recusado")
    ok(adm("POST", "/admin/hub/apps", {"id": "eco", "name": "Eco", "upstream": "http://127.0.0.1:18200", "status": "published", "visibility": "public"})[0] == 200, "app externo registrado")

    # login e visibilidade
    ana, bia = U(), U(); ok(ana.login("ana", "senha-ana-1") == 200 and bia.login("bia", "senha-bia-1") == 200, "login SRP no hub"); ok(U().login("ana", "errada123") == 401 and U().login("ninguem", "errada123") == 401, "senha errada e usuário inexistente dão a mesma resposta")
    ok(U().go("GET", "/api/me")[0] == 401, "API do painel exige sessão"); ids = lambda u: {a["id"] for a in me(u)["store"]}; ok(ids(ana) == {"eco"}, "rascunhos não aparecem na loja")
    adm("POST", "/admin/hub/apps", {"id": "orcador-3d", "status": "published", "visibility": "restricted"}); adm("POST", "/admin/hub/apps/orcador-3d/user", {"user": "ana", "allow": True})
    ok("orcador-3d" in ids(ana) and "orcador-3d" not in ids(bia), "app restrito aparece só para o usuário escolhido"); ok(bia.go("POST", "/api/apps/orcador-3d/install", {"price": 50})[0] == 404, "usuário não escolhido não instala")

    # compra
    ok(ana.go("POST", "/api/apps/orcador-3d/install", {"price": 50})[0] == 402, "sem saldo não instala"); adm("POST", "/admin/hub/packs", {"id": "p200", "name": "Inicial", "credits": 200, "cents": 1990})
    st, o, _ = ana.go("POST", "/api/orders", {"pack": "p200"}); q = parse_qs(urlsplit(o["checkout"]).query); ok(q["order"][0] == o["order"] and q["amount"][0] == "1990" and q["sig"][0] == hmac.new(PAYS.encode(), f"{o['order']}.1990.BRL".encode(), "sha256").hexdigest(), "pedido gera link de pagamento assinado")
    def wh(b, sec=PAYS, ts=None): raw, ts = json.dumps(b).encode(), str(int(ts or time.time())); return req(P["hub"], "POST", "/api/pay/webhook", raw, DOM, {"X-M3D-Timestamp": ts, "X-M3D-Signature": hmac.new(sec.encode(), ts.encode() + b"." + raw, "sha256").hexdigest()})[0]
    paid = {"order": o["order"], "status": "paid", "amount": 1990, "currency": "BRL", "payment_id": "pg1"}
    ok(wh(paid, "outro") == 401 and wh(paid, ts=time.time() - 900) == 401, "aviso de pagamento com assinatura falsa ou antiga recusado"); ok(wh({**paid, "amount": 1}) == 409, "valor divergente recusado"); ok(me(ana)["balance"] == 0, "nada creditado até aqui")
    th = [threading.Thread(target=wh, args=(paid,)) for _ in range(10)]; [t.start() for t in th]; [t.join() for t in th]; ok(me(ana)["balance"] == 200, "10 avisos simultâneos do mesmo pagamento creditam uma vez")
    st, o2, _ = bia.go("POST", "/api/orders", {"pack": "p200"}); ok(wh({**paid, "order": o2["order"]}) == 409, "o mesmo pagamento não quita dois pedidos")

    # instalação
    ok(ana.go("POST", "/api/apps/orcador-3d/install", {"price": 1})[0] == 409, "preço diferente do exibido não cobra"); res = []
    th = [threading.Thread(target=lambda: res.append(ana.go("POST", "/api/apps/orcador-3d/install", {"price": 50, "spend_limit": 5})[1])) for _ in range(8)]; [t.start() for t in th]; [t.join() for t in th]
    ok(me(ana)["balance"] == 150 and sum(r.get("cobrado", 0) for r in res) == 50, "8 cliques simultâneos em Instalar cobram uma vez")
    ok(ana.go("POST", "/api/apps/orcador-3d/uninstall", {})[0] == 200 and ana.open("orcador-3d")[0] == 403, "desinstalado não abre"); ok(ana.go("POST", "/api/apps/orcador-3d/install", {"price": 50, "spend_limit": 5})[1]["cobrado"] == 0 and me(ana)["balance"] == 150, "licença definitiva reinstala sem cobrar")

    # subdomínio, SSO e cobrança pelo app
    st, host, url = ana.open("orcador-3d"); ok(st == 302 and host.startswith("orcador.m3d.localhost"), "abre no subdomínio com entrada única"); u = urlsplit(url); ok(U().go("GET", u.path + "?" + u.query, host=host)[2].getheader("Location").startswith(HUB + "/?open="), "link de entrada não funciona duas vezes")
    st, b, _ = ana.go("GET", "/", host=host, raw=True); ok(st == 200 and "ana, você tem <b>150 TM3D" in b.decode(), "app herda identidade e saldo"); import re; key = re.search(r'name="key" value="(\w+)"', b.decode())[1]
    form = lambda k: ana.go("POST", "/", f"peca=Engrenagem&gramas=80&horas=4&key={k}".encode(), host, {"Content-Type": "application/x-www-form-urlencoded"}, raw=True)[1].decode()
    ok("Orçamento salvo" in form(key) and me(ana)["balance"] == 148, "app cobra 2 TM3D da carteira comum"); form(key); ok(me(ana)["balance"] == 148, "reenvio do mesmo formulário não cobra de novo"); form("k" * 12); ok("limite mensal" in form("z" * 12) and me(ana)["balance"] == 146, "limite mensal definido pelo usuário é respeitado")
    bal = me(ana)["balance"]; ana.go("POST", "/api/apps/orcador-3d/settings", {"spend_limit": 1000}); th = [threading.Thread(target=lambda i=i: ana.go("POST", "/__m3d/api/charge", {"amount": 40, "key": f"corrida-{i}"}, host)) for i in range(12)]; [t.start() for t in th]; [t.join() for t in th]; ok(me(ana)["balance"] == bal - 120, "12 cobranças simultâneas não deixam o saldo negativo")

    # isolamento
    ana.go("POST", "/api/apps/eco/install", {"price": 0}); _, eco, _ = ana.open("eco"); evil = {"Origin": "http://" + eco}
    ok(ana.go("POST", "/__m3d/api/charge", {"amount": 1, "key": "ataque-01"}, host, evil)[0] == 403 and ana.go("POST", "/api/orders", {"pack": "p200"}, hd=evil)[0] == 403, "um app não aciona outro app nem o painel em nome do usuário")
    st, h, r = ana.go("GET", "/p?q=1", host=eco, hd={"X-M3D-User": "root", "Cookie": ana.ck[eco] and "m3d_app=" + ana.ck[eco]["m3d_app"] + "; z=9"}); ok(h["X-M3D-User"] == "ana" and h["path"] == "/p?q=1" and h.get("Cookie") == "z=9", "identidade não é falsificável e a sessão não vaza para o app")
    ok(not r.getheader("X-Frame-Options") and "frame-ancestors 'self' " + HUB in r.getheader("Content-Security-Policy") and "Domain" not in str(r.msg.get_all("Set-Cookie")) and "roubo" not in str(r.msg), "cabeçalhos e cookies do app são saneados")
    ok(ana.go("GET", "/ir", host=eco)[2].getheader("Location") == f"http://{eco}/x?y=1", "redirecionamentos do app ficam no subdomínio"); ok(bia.go("GET", "/", host=host)[2].getheader("Location").startswith(HUB + "/go/orcador-3d"), "sem sessão, o subdomínio manda para o painel"); bia.ck[host] = {"m3d_app": ana.ck[eco]["m3d_app"]}; ok(bia.go("GET", "/", host=host)[0] == 302, "sessão de um app não vale em outro")
    ok(ana.go("GET", "/go/eco?p=//mal.exemplo")[2].getheader("Location").startswith(f"http://{eco}/__m3d/sso") and "mal.exemplo" not in ana.go("GET", "/go/eco?p=//mal.exemplo")[2].getheader("Location"), "redirecionamento aberto bloqueado")
    s = socket.create_connection(("127.0.0.1", P["hub"])); s.sendall(f"GET /ws HTTP/1.1\r\nHost: {eco}\r\nOrigin: http://{eco}\r\nCookie: m3d_app={ana.ck[eco]['m3d_app']}\r\nConnection: Upgrade\r\nUpgrade: websocket\r\n\r\n".encode()); time.sleep(.4); s.sendall(b"oi"); s.settimeout(3); buf = b""
    while b"eco:" not in buf: buf += s.recv(999)
    s.close(); ok(b"101" in buf and b"eco:oi" in buf, "WebSocket atravessa o gateway")
    k = adm("POST", "/admin/hub/apps/eco/key")[1]["key"]; tk = h["X-M3D-Token"]; ap = lambda app, key, t: req(P["int"], "GET", "/app/v1/me", hd={"X-M3D-App": app, "Authorization": "Bearer " + key, "X-M3D-Token": t})[0]; ok(ap("eco", k, tk) == 200 and ap("orcador-3d", k, tk) == 401 and ap("eco", "0" * 64, tk) == 401 and ap("eco", k, "x.y") == 401, "API dos apps exige a chave certa e o token do usuário")

    # web app: dados no cofre, por usuário
    for x in ("ana", "bia"): adm("POST", "/admin/hub/apps/contador/user", {"user": x, "installed": True})
    _, ch, _ = ana.open("contador"); b = ana.go("GET", "/", host=ch, raw=True)[1].decode(); ok('"user": "ana"' in b and "localStorage" in b, "administrador instala para usuário específico, sem cobrança"); ok(ana.go("PUT", "/__m3d/api/store", {"data": {"v": "segredo</script>"}}, ch)[0] == 200 and "segredo\\u003c/script>" in ana.go("GET", "/", host=ch, raw=True)[1].decode(), "localStorage do app fica no cofre e volta escapado")
    _, bh, _ = bia.open("contador"); ok("segredo" not in bia.go("GET", "/", host=bh, raw=True)[1].decode(), "outro usuário não vê esses dados"); raw = open(T + "/m3d.db", "rb").read(); ok(b"segredo<" not in raw and b"Engrenagem&" not in raw and b'"orcamentos"' not in raw, "dados cifrados no disco"); ok(os.stat(T + "/vault.key").st_mode & 0o777 == 0o600, "chave do cofre com acesso restrito")

    # estação legada
    def boot(u, p, kind="desktop"):
        c = A.Client(u, p); _, j, _ = req(P["api"], "POST", "/v1/boot/start", {"user": u, "device_id": u + "-pc", "kind": kind, "A": format(c.A, "x")}); return req(P["api"], "POST", "/v1/boot/finish", {"sid": j["sid"], "M1": c.process(bytes.fromhex(j["salt"]), int(j["B"], 16)).hex()})[1]
    f = boot("ana", "senha-ana-1"); i = f["profile"]["app_info"]; ok(i["contador"]["web"] and i["orcador-3d"]["url"] == HUB + "/go/orcador-3d" and "agenda" in i, "estação recebe no boot os apps instalados pelo hub"); tok = {"Authorization": "Bearer " + f["token"]}; ok(req(P["api"], "GET", "/v1/webapp/contador", hd=tok)[0] == 200, "estação baixa o web app")
    adm("POST", "/admin/hub/apps", {"id": "contador", "status": "suspended"}); ok(req(P["api"], "GET", "/v1/webapp/contador", hd=tok)[0] == 403 and ana.go("GET", "/", host=ch)[0] == 302 and "contador" not in boot("ana", "senha-ana-1")["profile"]["apps"], "app suspenso para no hub e nas estações")

    # assinatura
    adm("POST", "/admin/hub/wallets/bia", {"amount": 30, "memo": "cortesia"}); adm("POST", "/admin/hub/apps", {"id": "eco", "billing": "monthly", "price": 20}); ok(bia.go("POST", "/api/apps/eco/install", {"price": 20})[1]["cobrado"] == 20, "assinatura cobra o primeiro mês")
    def expire():
        d = sqlite3.connect(T + "/m3d.db", timeout=10); d.execute("UPDATE hub_installs SET expires=? WHERE user='bia' AND app='eco'", (time.time() - 1,)); d.commit(); d.close()
    expire(); m1 = me(bia); ok(m1["balance"] == 10 and not any(a["id"] == "eco" for a in m1["apps"]), "renovação sem saldo suspende o app, sem dívida"); adm("POST", "/admin/hub/wallets/bia", {"amount": 50, "memo": "cortesia"}); bia.go("POST", "/api/apps/eco/install", {"price": 20}); expire(); m2 = me(bia); ok(m2["balance"] == 20 and any(a["id"] == "eco" for a in m2["apps"]), "renovação com saldo cobra uma vez e mantém o app")

    # estorno, bloqueio, auditoria
    ok(wh({"order": o["order"], "status": "refunded"}) == 200 and me(ana)["balance"] == 0 and me(ana)["frozen"], "estorno de créditos já gastos zera o saldo e bloqueia a carteira"); ok(adm("GET", "/admin/hub/verify")[1]["ok"], "livro-razão íntegro"); ok(adm("POST", "/admin/hub/wallets/ana", {"amount": 5})[0] == 400, "ajuste sem motivo recusado")
    d = sqlite3.connect(T + "/m3d.db", timeout=10)
    try: d.execute("UPDATE hub_ledger SET amount=9999 WHERE id=1"); bad = False
    except sqlite3.DatabaseError: bad = True
    d.rollback(); ok(bad, "o banco recusa alterar lançamentos"); d.execute("DROP TRIGGER hub_ledger_nu"); d.execute("UPDATE hub_ledger SET amount=9999 WHERE id=1"); d.commit(); r = adm("GET", "/admin/hub/verify")[1]; ok(not r["ok"] and r["primeiro_invalido"] == 1, "adulteração direta no banco é detectada"); d.execute("UPDATE hub_ledger SET amount=200 WHERE id=1"); d.commit(); d.close()

    # ciclo de vida
    x = ana.go("GET", "/api/export")[1]; ok(len(x["ledger"]) > 5 and "orcador-3d" in x["data"], "usuário exporta dados e extrato"); adm("POST", "/admin/users/ana/password", {"password": "nova-senha-1"}); ok(ana.go("GET", "/api/me")[0] == 401 and ana.go("GET", "/", host=eco)[0] == 302, "trocar a senha encerra o painel e os apps abertos")
    srv.terminate(); srv.wait(); srv = start(); ok(bia.go("GET", "/api/me")[0] == 200, "sessões e carteira sobrevivem a reinício"); adm("POST", "/admin/users/bia/delete"); adm("POST", "/admin/users", {"name": "bia", "password": "senha-bia-2", "apps": []}); b2 = U(); b2.login("bia", "senha-bia-2"); ok(me(b2)["balance"] == 0 and not me(b2)["ledger"], "usuário recriado com o mesmo nome não herda a carteira")
    st, _ = adm("POST", "/admin/packages/orcador-3d/uninstall", {}); ok(st == 200 and "orcador-3d" not in {a["id"] for a in adm("GET", "/admin/hub")[1]["apps"]}, "desinstalar o pacote tira o app do marketplace"); adm("POST", "/admin/packages/orcador-3d/stop")
    # compra nativa: Stripe e Mercado Pago (servidores simulados)
    srv.terminate(); srv.wait(); SES, PAYM, SK = {}, {}, "whsec_teste"
    class Pay(BaseHTTPRequestHandler):
        def log_message(s, *a): pass
        def js(s, code, o): b = json.dumps(o).encode(); s.send_response(code); s.send_header("Content-Length", str(len(b))); s.end_headers(); s.wfile.write(b)
        def do_POST(s):
            raw = s.rfile.read(int(s.headers["Content-Length"])).decode()
            if s.path == "/checkout/preferences": f = json.loads(raw); PAYM["ref"] = f; return s.js(201, {"id": "pref1", "init_point": "https://mp.exemplo/pagar"})
            f = {k: v[0] for k, v in parse_qs(raw).items()}
            if "payment_method_configuration" in f: return s.js(400, {"error": {"message": "No such payment_method_configuration", "param": "payment_method_configuration"}})
            i = "cs_%d" % (len(SES) + 1); SES[i] = {"id": i, "url": "https://checkout.stripe.com/c/" + i, "client_reference_id": f["client_reference_id"], "amount_total": int(f["line_items[0][price_data][unit_amount]"]), "currency": "brl", "payment_status": "unpaid", "status": "open", "payment_intent": None}; s.js(200, SES[i])
        def do_GET(s): k = s.path.rsplit("/", 1)[1]; s.js(200, SES[k] if k in SES else PAYM[k])
    threading.Thread(target=ThreadingHTTPServer(("127.0.0.1", 18300), Pay).serve_forever, daemon=True).start(); [env.pop(k) for k in ("M3D_PAY_CHECKOUT_URL", "M3D_PAY_SECRET")]
    env.update(STRIPE_SECRET_KEY="sk_test_x", STRIPE_PMC_TEST="pmc_de_outra_conta", STRIPE_WEBHOOK_SECRET=SK, M3D_STRIPE_API="http://127.0.0.1:18300", M3D_MP_API="http://127.0.0.1:18300"); srv = start(); bb = U(); bb.login("bia", "senha-bia-2")
    pk = adm("GET", "/admin/hub")[1]["packs"]; ok([(p["credits"], p["cents"], p["active"]) for p in pk if p["id"] in ("p1", "p2", "p3")] == [(100, 1990, 0), (330, 4990, 0), (920, 11990, 0)], "tabela de créditos do APPet vem cadastrada e oculta")
    buy = lambda: bb.go("POST", "/api/orders", {"pack": "p200"})[1]; o1 = buy(); s1 = SES["cs_1"]; ok(o1["checkout"] == s1["url"] and s1["client_reference_id"] == o1["order"], "pedido abre o Stripe Checkout, mesmo com pmc_ inválida"); chk = lambda o: bb.go("POST", f"/api/orders/{o['order']}/check", {})[1]["status"]; ok(chk(o1) == "pendente" and me(bb)["balance"] == 0, "voltar sem pagar não credita")
    def ev(t, ob, sec=SK, ts=None): raw, ts = json.dumps({"type": t, "data": {"object": ob}}).encode(), str(int(ts or time.time())); return req(P["hub"], "POST", "/api/pay/webhook/stripe", raw, DOM, {"Stripe-Signature": f"t={ts},v1=" + "0" * 64 + ",v1=" + hmac.new(sec.encode(), ts.encode() + b"." + raw, "sha256").hexdigest()})[0]
    s1.update(payment_status="paid", status="complete", payment_intent="pi_1"); ok(ev("checkout.session.completed", s1, "whsec_falso") == 401 and ev("checkout.session.completed", s1, ts=time.time() - 999) == 401 and me(bb)["balance"] == 0, "webhook do Stripe falso ou antigo recusado")
    ok(ev("checkout.session.completed", {**s1, "client_reference_id": "ord_do_appet"}) == 200 and me(bb)["balance"] == 0, "venda de outro app da mesma conta é ignorada"); th = [threading.Thread(target=f_, args=a_) for f_, a_ in [(ev, ("checkout.session.completed", s1)), (chk, (o1,))] * 4]; [t.start() for t in th]; [t.join() for t in th]; ok(me(bb)["balance"] == 200, "webhook e retorno simultâneos creditam uma vez")
    o2 = buy(); SES["cs_2"].update(payment_status="paid", amount_total=1, payment_intent="pi_2"); ok(chk(o2) == "pendente" and me(bb)["balance"] == 200, "valor pago diferente não credita"); SES["cs_2"].update(amount_total=1990); ok(chk(o2) == "pago" and me(bb)["balance"] == 400, "sem webhook, o retorno ao painel confirma no Stripe")
    ok(adm("POST", f"/admin/hub/orders/{o2['order']}/refund", {})[0] == 409, "estorno de compra online é feito no Stripe"); ev("charge.refunded", {"payment_intent": "pi_2", "refunded": False}); ok(me(bb)["balance"] == 400, "reembolso parcial não mexe sozinho no saldo"); ev("charge.refunded", {"payment_intent": "pi_2", "refunded": True}); ok(me(bb)["balance"] == 200 and not me(bb)["frozen"], "reembolso no Stripe retira os créditos"); o3 = buy(); ev("checkout.session.expired", {**SES["cs_3"], "status": "expired"}); ok(chk(o3) == "cancelado", "checkout expirado cancela o pedido")
    srv.terminate(); srv.wait(); env.update(PAYMENT_PROVIDER="mercadopago", MERCADOPAGO_ACCESS_TOKEN="t"); srv = start(); o4 = buy(); PAYM["77"] = {"external_reference": o4["order"], "status": "approved", "transaction_amount": 19.9, "currency_id": "BRL"}; mpw = lambda i: req(P["hub"], "POST", "/api/pay/webhook/mercadopago", {"data": {"id": i}}, DOM)[0]; mpw("77"); mpw("77"); ok(o4["checkout"] == "https://mp.exemplo/pagar" and me(bb)["balance"] == 400, "Mercado Pago credita uma vez"); ok(adm("GET", "/admin/hub/verify")[1]["ok"], "livro-razão íntegro ao final")
    for _ in range(6): last = U().login("bia", "errada999")
    ok(last == 429, "força bruta bloqueia a conta"); print(f"\n{n_ok} verificações passaram")
finally:
    if srv: srv.terminate(); srv.wait()
    try: [os.killpg(r[0], 15) for r in sqlite3.connect(T + "/m3d.db").execute("SELECT pid FROM packages WHERE pid>0")]
    except (OSError, sqlite3.Error): pass
    log = open(T + "/log").read(); print("log do servidor:\n" + log if "hub:" in log.lower().replace("hub :", "") else "", end=""); shutil.rmtree(T, ignore_errors=True)
