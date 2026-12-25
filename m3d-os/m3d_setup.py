#!/usr/bin/env python3
"""OS.m3d.pro - instalador mestre multiplataforma (Linux, macOS e Windows).
Identifica o que esta máquina precisa e configura os serviços. Papéis:
  servidor      instala o m3d-server, configura o serviço (systemd/launchd/Agendador), cria catálogo, usuários e estações e gera os pacotes
  estacao       instala o agente numa estação a partir de um pacote (pasta provision/) e configura o serviço
  ferramentas   instala o que falta (adb, libimobiledevice) para instalar estações por cabo
  detect        só mostra o diagnóstico
Uso: instalar [detect] [--papel P] [--plano F] [--provision DIR] [--saida D] [--dry-run] [--yes] [--sem-servico]"""
import argparse, base64, hashlib, hmac, io, json, os, platform, secrets, shutil, ssl, struct, subprocess, sys, time, urllib.error, urllib.parse, urllib.request, zipfile
HERE = os.path.dirname(os.path.abspath(__file__)); COMP = os.path.join(HERE, "componentes"); OS = platform.system()
DEF_APPS = {"agenda", "chat", "mapa", "estoque", "os", "rede", "tickets", "cofre", "metricas"}
PLATS = {"android": ("phone", "watch"), "ios": ("phone", "watch"), "macos": ("desktop",), "linux": ("desktop",)}
DEF_PLAT = {"desktop": "linux", "phone": "android", "watch": "android"}
HOW = {"linux": "num computador Linux com o disco USB conectado: sudo sh instalar.sh --disk /dev/sdX   (APAGA o disco)", "macos": "no próprio Mac: sudo sh instalar.sh",
       "android": "num computador com o aparelho por cabo USB (adb): sh instalar.sh --serial SERIAL   (Windows: instalar.bat)", "ios": "num Mac/Linux com o iPhone por cabo: sh instalar.sh --udid UDID"}
SERVER_FILES = ["m3d_server.py", "m3d_auth.py", "m3d_admin_ext.py", "m3d_packages.py", "m3d_hub.py", "m3d_auth_social.py", "hub.html", "m3d_webconv.py", "m3d_pki.py", "m3d_run.py", "console.html", "m3d_installer.py", "m3d_agent.py", "m3d_boot_client.py", "shell.html"]
STATION_FILES = ["m3d_agent.py", "m3d_boot_client.py", "m3d_auth.py", "m3d_run.py", "shell.html"]
TOOLS = {"adb": {"apt-get": ["adb"], "dnf": ["android-tools"], "brew": ["android-platform-tools"], "winget": ["Google.PlatformTools"]},
         "ideviceinstaller": {"apt-get": ["libimobiledevice-utils", "ideviceinstaller", "ifuse"], "dnf": ["libimobiledevice-utils", "ideviceinstaller", "ifuse"], "brew": ["libimobiledevice", "ideviceinstaller"]}}
def die(m): sys.exit("✖ " + m)
def step(n, t): print(f"\n[{n}] {t}")
def have(x): return shutil.which(x) is not None
def has_crypto():
    try: import cryptography; return True
    except ImportError: return False
def is_admin():
    try: return os.geteuid() == 0
    except AttributeError:
        import ctypes; return bool(ctypes.windll.shell32.IsUserAnAdmin())
def pkgmgr(): return next((m for m in ("apt-get", "dnf", "brew", "winget") if have(m)), None)
def svc_kind(osn=None):
    osn = osn or OS; return "launchd" if osn == "Darwin" else "schtasks" if osn == "Windows" else ("systemd" if have("systemctl") and os.path.isdir("/run/systemd/system") else None)
def totp(sec, off=0):
    h = hmac.new(base64.b32decode(sec), struct.pack(">Q", int(time.time() // 30) + off), "sha1").digest(); o = h[-1] & 15
    return "%06d" % ((struct.unpack(">I", h[o:o + 4])[0] & 0x7FFFFFFF) % 10**6)
def private(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True); fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f: f.write(text)
def kv(path):
    try: return dict(l.rstrip("\n").split("=", 1) for l in open(path, encoding="utf-8") if "=" in l)
    except OSError: return {}
def run(cmd, **k):
    r = subprocess.run(cmd, **k)
    if r.returncode: die("falhou: " + " ".join(map(str, cmd)))
    return r

# ---------- diagnóstico ----------
def needed_tools(pl):
    n = set()
    for e in (pl or {}).get("estacoes", []):
        pf = e.get("plataforma") or DEF_PLAT[e["tipo"]]
        if pf == "android": n.add("adb")
        if pf == "ios" and OS != "Windows": n.add("ideviceinstaller")
    return n
def detect(pl=None, prov=None):
    print(f"Sistema: {OS} {platform.machine()} | Python {platform.python_version()} | administrador: {'sim' if is_admin() else 'não'}")
    print(f"Gerenciador de pacotes: {pkgmgr() or 'nenhum'} | Serviços: {svc_kind() or 'indisponível (será usado início em segundo plano)'}")
    for k, v in (("cryptography (Python)", has_crypto()), ("adb", have("adb")), ("ideviceinstaller", have("ideviceinstaller")), ("ifuse", have("ifuse")), ("docker (opcional)", have("docker"))): print(f"  {'✔' if v else '✖'} {k}")
    if OS != "Linux": print("  ℹ gravação de imagem em disco USB (desktop Linux) só é suportada em hosts Linux")
    roles = ["estacao"] if prov else (["servidor", "ferramentas"] if pl else [])
    print("Papel recomendado:", " + ".join(roles) if roles else "nenhum (edite plano.json para instalar o servidor, ou passe --provision para uma estação)"); return roles

# ---------- serviços ----------
def svc_spec(osn, name, py, runpy, envf, script, args, user_scope, rw, logdir):
    """Gera (tipo, caminho do arquivo|None, conteúdo, comandos de ativação) para o SO informado."""
    cmd = [py, runpy, envf, script] + list(args)
    if osn == "Darwin":
        base = os.path.expanduser("~/Library/LaunchAgents") if user_scope else "/Library/LaunchDaemons"; path = f"{base}/pro.m3d.{name}.plist"
        pl = "".join(f"<string>{x}</string>" for x in cmd); lg = os.path.join(logdir, name + ".log")
        return ("launchd", path, f'<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">\n<plist version="1.0"><dict><key>Label</key><string>pro.m3d.{name}</string><key>ProgramArguments</key><array>{pl}</array><key>RunAtLoad</key><true/><key>KeepAlive</key><true/><key>StandardOutPath</key><string>{lg}</string><key>StandardErrorPath</key><string>{lg}</string></dict></plist>\n', [["launchctl", "load", "-w", path]])
    if osn == "Windows":
        tr = " ".join('"%s"' % x for x in cmd); tn = f"pro-m3d-{name}"
        sc = ["/SC", "ONLOGON"] if user_scope else ["/SC", "ONSTART", "/RU", "SYSTEM", "/RL", "HIGHEST"]
        return ("schtasks", None, tr, [["schtasks", "/Create", "/TN", tn, "/TR", tr, "/F"] + sc, ["schtasks", "/Run", "/TN", tn]])
    ex = " ".join('"%s"' % x for x in cmd); path = f"/etc/systemd/system/m3d-{name}.service"
    return ("systemd", path, f"[Unit]\nDescription=OS.m3d.pro {name}\nAfter=network-online.target\n\n[Service]\nUser={'m3d' if name == 'server' else 'root'}\nExecStart={ex}\nRestart=on-failure\nNoNewPrivileges=yes\nProtectSystem=strict\nProtectHome=yes\nPrivateTmp=yes\nReadWritePaths={rw}\n\n[Install]\nWantedBy=multi-user.target\n",
            [["systemctl", "daemon-reload"], ["systemctl", "enable", "--now", f"m3d-{name}"]])
def start_bg(py, runpy, envf, script, args, log):
    f = open(log, "ab"); kw = {"creationflags": 0x00000208} if OS == "Windows" else {"start_new_session": True}
    subprocess.Popen([py, runpy, envf, script] + list(args), stdout=f, stderr=subprocess.STDOUT, **kw)
def install_service(name, py, runpy, envf, script, args, user_scope, rw, logdir, a, use=True):
    kind, path, content, cmds = svc_spec(OS, name, py, runpy, envf, script, args, user_scope, rw, logdir)
    if a.dry_run or a.sem_servico or not use or kind != svc_kind() or (not user_scope and not is_admin()):
        why = "simulação" if a.dry_run else "--sem-servico" if a.sem_servico else "sem privilégio de administrador" if not (user_scope or is_admin()) else "serviço desativado"
        print(f"  ℹ serviço NÃO configurado ({why}); iniciando em segundo plano"); return False
    if path:
        os.makedirs(os.path.dirname(path), exist_ok=True); open(path, "w").write(content)
    for c in cmds: run(c)
    print(f"  ✔ serviço {kind} configurado: {path or 'pro-m3d-' + name}"); return True

# ---------- plano ----------
def validate(pl):
    s = pl.get("servidor", {})
    if not s.get("host") or s["host"].startswith("EDITE"): die("edite plano.json: defina servidor.host (IP ou nome DNS do servidor)")
    cat = DEF_APPS | {x["id"] for x in pl.get("catalogo", [])}; us = {u["nome"] for u in pl.get("usuarios", [])}
    for u in pl.get("usuarios", []):
        for x in u.get("apps", []):
            if x not in cat: die(f"usuário {u['nome']}: app desconhecido '{x}'")
    for e in pl.get("estacoes", []):
        if e["usuario"] not in us: die(f"estação {e['id']}: usuário '{e['usuario']}' não está no plano")
        pf = e.get("plataforma") or DEF_PLAT[e["tipo"]]
        if e["tipo"] not in PLATS.get(pf, ()): die(f"estação {e['id']}: {pf} não suporta {e['tipo']}")
    for x in pl.get("artefatos", []):
        if x["tipo"] not in PLATS.get(x["plataforma"], ()): die(f"artefato {x['arquivo']}: combinação inválida")
def show(pl, out):
    s = pl["servidor"]; print(f"\nPLANO\n  1. SERVIDOR  {s['host']} (esta máquina) → {s['prefixo']} | API :{s['porta_api']} | console :{s['porta_admin']} | admin '{s['admin']}' + 2FA | mTLS: {'sim' if s.get('mtls') else 'não'} | serviço: {'sim' if s.get('servico', s.get('systemd', True)) else 'não'}")
    print(f"  1b. HUB      {hub_cfg(s)['url']} (porta {hub_cfg(s)['porta']}) | apps em {hub_names(s)[1]} | pagamento: {hub_cfg(s)['pagamento'].get('nome') or 'confirmação manual'}")
    print(f"  2. CATÁLOGO {len(pl.get('catalogo', []))} app(s) novo(s) | USUÁRIOS {len(pl.get('usuarios', []))} | ARTEFATOS {len(pl.get('artefatos', []))}")
    for e in pl.get("estacoes", []): print(f"  3. ESTAÇÃO  {e['id']:<16} {e['tipo']:<8} {e.get('plataforma') or DEF_PLAT[e['tipo']]:<8} usuário {e['usuario']}")
    t = needed_tools(pl); print("  4. FERRAMENTAS desta máquina:", ", ".join(f"{x} ({'ok' if have(x) else 'falta'})" for x in sorted(t)) or "nenhuma necessária")

class Api:
    def __init__(s, port, ca): s.base = f"https://127.0.0.1:{port}"; s.tok = None; s.ctx = ssl.create_default_context(cafile=ca); s.ctx.check_hostname = False
    def call(s, path, body=None, raw=None, q=""):
        data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
        r = urllib.request.Request(s.base + path + q, data=data, headers={"Content-Type": "application/json", **({"Authorization": "Bearer " + s.tok} if s.tok else {})})
        try:
            with urllib.request.urlopen(r, context=s.ctx, timeout=300) as x: return x.status, x.read()
        except urllib.error.HTTPError as e: return e.code, e.read()
        except Exception: return 0, b""
    def j(s, *a, **k):
        st, b = s.call(*a, **k); return st, (json.loads(b) if b.startswith((b"{", b"[")) else b)

def venv_py(pre): return os.path.join(pre, "venv", *(["Scripts", "python.exe"] if OS == "Windows" else ["bin", "python"]))
def ensure_crypto(pre, a):
    if has_crypto(): return sys.executable
    py = venv_py(pre)
    if os.path.exists(py) or a.dry_run: return py
    print("  › instalando a dependência 'cryptography' em ambiente virtual (requer internet)"); import venv; os.makedirs(pre, exist_ok=True)
    venv.create(os.path.join(pre, "venv"), with_pip=True); run([py, "-m", "pip", "install", "--quiet", "cryptography"]); return py

# ---------- hub de soluções ----------
def hub_cfg(s): return {"url": "https://m3d.localhost:8090", "porta": 8090, "porta_interna": 8091, "dominio_apps": "", "atras_de_proxy": False, "certificado": "", "chave": "", "pagamento": {}, **(s.get("hub") or {})}
def hub_names(s):
    h = hub_cfg(s); n = urllib.parse.urlsplit(h["url"]).hostname; return [n, "*." + (h["dominio_apps"] or n)]
def hub_env(s, D):
    h = hub_cfg(s); p = h["pagamento"]; L = {"M3D_HUB_URL": h["url"], "M3D_HUB_PORT": h["porta"], "M3D_HUB_API_PORT": h["porta_interna"], "M3D_VAULT_KEY": os.path.join(D, "vault.key")}
    if h["dominio_apps"]: L["M3D_HUB_APPS_DOMAIN"] = h["dominio_apps"]
    if h["atras_de_proxy"]: L.update({"M3D_HUB_PLAIN": "1", "M3D_HUB_TRUST_PROXY": "1", "M3D_HUB_BIND": "127.0.0.1"})
    if h["certificado"] and h["chave"]: L.update({"M3D_HUB_CERT": h["certificado"], "M3D_HUB_KEY": h["chave"]})
    for k, v in (("nome", "M3D_PAY_NAME"), ("checkout_url", "M3D_PAY_CHECKOUT_URL"), ("segredo", "M3D_PAY_SECRET")):
        if p.get(k): L[v] = p[k]
    return L

# ---------- papel: servidor ----------
def role_server(pl, a):
    s = pl["servidor"]; out = a.saida; pre = s["prefixo"]; A, D = os.path.join(pre, "app"), os.path.join(pre, "data"); envf = os.path.join(pre, "etc", "m3d.env"); ca = os.path.join(D, "pki", "ca.crt"); cf = os.path.join(out, "credenciais-admin.txt")
    use_svc = s.get("servico", s.get("systemd", True)); step(1, "instalando o servidor"); py = ensure_crypto(pre, a)
    if os.path.exists(envf):
        print("  › já instalado; reaproveitando"); c = kv(cf); pw, sec = c.get("senha") or os.environ.get("M3D_SETUP_ADMIN_PASSWORD"), c.get("totp") or os.environ.get("M3D_SETUP_ADMIN_TOTP")
        if not (pw and sec): die(f"servidor já instalado e sem credenciais do admin: defina M3D_SETUP_ADMIN_PASSWORD e M3D_SETUP_ADMIN_TOTP ou use {cf}")
    else:
        for d in (A, D, os.path.join(pre, "etc")): os.makedirs(d, exist_ok=True)
        for f in SERVER_FILES: shutil.copy(os.path.join(COMP, f), A)
        if os.path.isdir(os.path.join(COMP, "desktop-image")): shutil.copytree(os.path.join(COMP, "desktop-image"), os.path.join(A, "desktop-image"), dirs_exist_ok=True)
        if os.path.isdir(os.path.join(COMP, "docs")): shutil.copytree(os.path.join(COMP, "docs"), os.path.join(A, "docs"), dirs_exist_ok=True)
        run([py, os.path.join(A, "m3d_pki.py"), "init", os.path.join(D, "pki")]); run([py, os.path.join(A, "m3d_pki.py"), "server", os.path.join(D, "pki"), s["host"], *hub_names(s)])
        L = {"M3D_SECRET": secrets.token_hex(32), "M3D_DB": os.path.join(D, "m3d.db"), "M3D_PKI_DIR": os.path.join(D, "pki"), "M3D_APPS_DIR": os.path.join(D, "apps"), "M3D_CERT": os.path.join(D, "pki", "server.crt"), "M3D_KEY": os.path.join(D, "pki", "server.key"),
             "M3D_API_PORT": s["porta_api"], "M3D_ADMIN_PORT": s["porta_admin"], "M3D_PUBLIC_URL": f"https://{s['host']}:{s['porta_api']}"}
        if s.get("mtls"): L["M3D_CA"] = ca
        if s.get("instalacao_apps"): L["M3D_ALLOW_APP_INSTALL"] = "1"; L["M3D_SVC_DIR"] = os.path.join(D, "services")
        L.update(hub_env(s, D))
        if s.get("permitir_admin"): L["M3D_ADMIN_ALLOW"] = s["permitir_admin"]
        private(envf, "".join(f"{k}={v}\n" for k, v in L.items()))
        pw, sec = secrets.token_urlsafe(14), base64.b32encode(os.urandom(10)).decode()
        run([py, os.path.join(A, "m3d_run.py"), envf, os.path.join(A, "m3d_server.py"), "--init-admin", s["admin"]], env={**os.environ, "M3D_ADMIN_PASSWORD": pw, "M3D_ADMIN_TOTP": sec}, stdout=subprocess.DEVNULL)
        private(cf, f"usuario={s['admin']}\nsenha={pw}\ntotp={sec}\n"); print(f"  ✔ servidor instalado em {pre}; credenciais do admin em {cf} (modo restrito) — guarde com segurança e apague depois")
    step(2, "configurando o serviço e iniciando"); api = Api(s["porta_admin"], ca); script = os.path.join(A, "m3d_server.py"); rp = os.path.join(A, "m3d_run.py")
    if OS == "Linux" and use_svc and svc_kind() == "systemd" and is_admin() and not a.dry_run and not a.sem_servico and not os.path.exists("/etc/systemd/system/m3d-server.service"):
        if subprocess.run(["id", "m3d"], capture_output=True).returncode: run(["useradd", "-r", "-s", "/usr/sbin/nologin", "m3d"])
        run(["chown", "-R", "m3d", D, os.path.join(pre, "etc")])
    done = install_service("server", py, rp, envf, script, [], False, D, pre, a, use_svc)
    if not done and api.call("/")[0] != 200 and not a.dry_run: start_bg(py, rp, envf, script, [], os.path.join(pre, "server.log"))
    if not a.dry_run:
        for _ in range(60):
            if api.call("/")[0] == 200: break
            time.sleep(0.5)
        else: die("o servidor não respondeu (veja server.log)")
    print("  ✔ servidor no ar")
    st, j = api.j("/admin/login", {"user": s["admin"], "password": pw, "otp": totp(sec)})
    if st != 200: die(f"login do admin falhou: {j}")
    api.tok = j["session"]
    if a.papel == "servidor-minimo": return
    step(3, "configurando catálogo, usuários, artefatos e estações"); pend = []
    for x in pl.get("catalogo", []): print("  › app", x["id"], api.j("/admin/apps", {"id": x["id"], "name": x["nome"], "icon": x.get("icone", "▫️"), "kinds": x["tipos"], "description": x.get("descricao", "")})[0])
    uf = os.path.join(out, "credenciais-usuarios.txt"); known = kv(uf)
    for u in pl.get("usuarios", []):
        known[u["nome"]] = u.get("senha") or known.get(u["nome"]) or secrets.token_urlsafe(10)
        print("  › usuário", u["nome"], api.j("/admin/users", {"name": u["nome"], "password": known[u["nome"]], "apps": u.get("apps", [])})[0])
    private(uf, "".join(f"{k}={v}\n" for k, v in known.items()))
    for x in pl.get("artefatos", []):
        p = x["arquivo"] if os.path.isabs(x["arquivo"]) else os.path.join(HERE, x["arquivo"])
        if not os.path.isfile(p): pend.append(f"artefato ausente: {x['arquivo']} ({x['plataforma']}/{x['tipo']}) — coloque o arquivo e rode de novo"); continue
        q = "?" + urllib.parse.urlencode({"platform": x["plataforma"], "kind": x["tipo"], "name": os.path.basename(p), "version": x.get("versao", "0.2.0"), "package": x.get("pacote", "pro.m3d.shell")})
        print("  › artefato", os.path.basename(p), api.j("/admin/artifacts", raw=open(p, "rb").read(), q=q)[0])
    for e in pl.get("estacoes", []): print("  › estação", e["id"], api.j("/admin/devices", {"id": e["id"], "kind": e["tipo"], "user": e["usuario"]})[0])
    step(4, "gerando os pacotes das estações"); rows = []; os.makedirs(os.path.join(out, "pacotes"), exist_ok=True)
    for e in pl.get("estacoes", []):
        pf = e.get("plataforma") or DEF_PLAT[e["tipo"]]; st, b = api.call(f"/admin/devices/{e['id']}/package", {"platform": pf})
        if st != 200: pend.append(f"pacote de {e['id']} falhou: {b[:120]!r}"); continue
        fn = os.path.join(out, "pacotes", f"m3d-{e['id']}-{pf}.zip"); open(fn, "wb").write(b); has = "apps/manifest.json" in zipfile.ZipFile(io.BytesIO(b)).namelist()
        if not has: pend.append(f"{e['id']}: pacote sem imagem/app de {pf}/{e['tipo']} (artefato não registrado)")
        print("  ›", os.path.basename(fn), "(com artefato)" if has else "(SEM artefato)"); rows.append((e, pf, fn, has))
    step(5, "relatório"); r = ["# OS.m3d.pro — o que instalar e onde\n", f"## 1. Servidor (esta máquina: {s['host']}, {OS})\n- Console web: https://{s['host']}:{s['porta_admin']}  (usuário `{s['admin']}` + senha + 2FA; dados em `{cf}`)\n- API dos dispositivos: https://{s['host']}:{s['porta_api']}\n- Hub dos usuários: {hub_cfg(s)['url']} (apps em {hub_names(s)[1]}; aponte o DNS dos dois para este servidor)\n- Cofre: `{os.path.join(D, 'vault.key')}` — faça backup junto com o banco; sem ele os dados dos apps não abrem\n- CA para distribuir: `{ca}`\n- Instalado em `{pre}`; arquivo de configuração `{envf}`\n",
         "## 2. Usuários\nSenhas em `" + uf + "` (modo restrito).\n", "## 3. Estações\n| Estação | Tipo | Plataforma | Pacote | Artefato | Como instalar |\n|---|---|---|---|---|---|"]
    r += [f"| {e['id']} | {e['tipo']} | {pf} | `{os.path.relpath(fn, out)}` | {'sim' if has else '**faltando**'} | {HOW[pf]} |" for e, pf, fn, has in rows]
    r += ["\nApós instalar o sistema numa estação com imagem própria, ele inicia sozinho. Para apenas rodar o agente num computador existente: `instalar --papel estacao --provision <pasta provision do pacote>`.", "Cada pacote contém a chave privada da estação: transporte e guarde com cuidado."] + (["\n## Pendências\n"] + [f"- {x}" for x in pend] if pend else [])
    open(os.path.join(out, "RELATORIO.md"), "w", encoding="utf-8").write("\n".join(r) + "\n"); print("  ✔", os.path.join(out, "RELATORIO.md")); return pend

# ---------- papel: ferramentas ----------
def role_tools(pl, a):
    step(6, "ferramentas para instalar estações por cabo"); miss = [t for t in sorted(needed_tools(pl)) if not have(t)]
    if not miss: print("  ✔ nada a instalar"); return
    pm = pkgmgr()
    for t in miss:
        pk = TOOLS[t].get(pm) if pm else None
        if not pk: print(f"  ✖ {t}: instale manualmente (sem receita para {pm or 'este sistema'})"); continue
        c = {"apt-get": ["apt-get", "install", "-y"], "dnf": ["dnf", "install", "-y"], "brew": ["brew", "install"], "winget": ["winget", "install", "-e", "--id"]}[pm] + (pk if pm != "winget" else pk[:1])
        if pm in ("apt-get", "dnf") and not is_admin() and have("sudo"): c = ["sudo"] + c
        print("  ›", " ".join(c))
        if not a.dry_run and (a.yes or input("    executar? [s/N] ").lower() == "s"): subprocess.run(c)

# ---------- papel: estação ----------
def role_station(a):
    prov = a.provision or os.path.join(HERE, "provision")
    if not os.path.isfile(os.path.join(prov, "m3d.conf")): die(f"pasta de provisão não encontrada: {prov} (use o conteúdo 'provision' do pacote da estação)")
    c = kv(os.path.join(prov, "m3d.conf")); pre = a.prefixo_estacao or (os.path.join(os.environ.get("ProgramData", "C:\\ProgramData"), "m3d-estacao") if OS == "Windows" else "/opt/m3d-estacao" if is_admin() else os.path.expanduser("~/.m3d-estacao"))
    step(1, f"instalando a estação {c.get('DEVICE_ID')} ({c.get('KIND')}) em {pre}"); py = ensure_crypto(pre, a); A = os.path.join(pre, "app"); P = os.path.join(pre, "provision")
    if a.dry_run: print("  (simulação)"); return
    for d in (A, P, os.path.join(pre, "cache")): os.makedirs(d, exist_ok=True)
    for f in STATION_FILES: shutil.copy(os.path.join(COMP, f), A)
    for f in os.listdir(prov): shutil.copy(os.path.join(prov, f), P)
    if os.path.exists(os.path.join(P, "device.key")): os.chmod(os.path.join(P, "device.key"), 0o600)
    envf = os.path.join(pre, "m3d.env"); private(envf, "M3D_STATION=1\n")
    args = ["--server", c["SERVER"], "--device-id", c["DEVICE_ID"], "--kind", c.get("KIND", "desktop"), "--cache-dir", os.path.join(pre, "cache")]
    if os.path.exists(os.path.join(P, "ca.crt")): args += ["--ca", os.path.join(P, "ca.crt")]
    if os.path.exists(os.path.join(P, "device.crt")): args += ["--cert", os.path.join(P, "device.crt"), "--key", os.path.join(P, "device.key")]
    step(2, "configurando o serviço do agente")
    user = OS != "Linux"; script = os.path.join(A, "m3d_agent.py")
    if not install_service("estacao", py, os.path.join(A, "m3d_run.py"), envf, script, args, user, pre, pre, a): start_bg(py, os.path.join(A, "m3d_run.py"), envf, script, args, os.path.join(pre, "agente.log"))
    print("  ✔ agente em http://127.0.0.1:7777 (tela de login do m3d-shell)")

def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter); ap.add_argument("cmd", nargs="?", choices=["detect"])
    ap.add_argument("--papel", choices=["servidor", "estacao", "ferramentas", "servidor-minimo"]); ap.add_argument("--plano", default=os.path.join(HERE, "plano.json")); ap.add_argument("--provision"); ap.add_argument("--prefixo-estacao")
    ap.add_argument("--saida", default=os.path.join(HERE, "saida")); ap.add_argument("--dry-run", action="store_true"); ap.add_argument("--yes", action="store_true"); ap.add_argument("--sem-servico", action="store_true")
    a = ap.parse_args(); step(0, "verificando a integridade dos componentes"); bad = []
    for l in open(os.path.join(HERE, "SHA256SUMS")):
        h, f = l.rstrip("\n").split("  ", 1); p = os.path.join(HERE, f)
        if not os.path.isfile(p) or hashlib.sha256(open(p, "rb").read()).hexdigest() != h: bad.append(f)
    if bad: die("arquivos alterados ou ausentes: " + ", ".join(bad))
    print("  ✔ SHA-256 de todos os componentes confere")
    pl = json.load(open(a.plano, encoding="utf-8")) if os.path.exists(a.plano) else None; prov = a.provision or (os.path.join(HERE, "provision") if os.path.isdir(os.path.join(HERE, "provision")) else None)
    print(); roles = detect(pl, prov)
    if a.cmd == "detect": return
    if a.papel: roles = {"servidor-minimo": ["servidor"]}.get(a.papel, [a.papel])
    if not roles: die("nada a fazer")
    if "servidor" in roles:
        validate(pl); show(pl, a.saida)
    if a.dry_run: print("\n(simulação) papéis:", ", ".join(roles), "- nada foi alterado."); return
    if not a.yes and input(f"\nExecutar ({', '.join(roles)})? Digite SIM: ") != "SIM": die("cancelado")
    pend = []
    if "servidor" in roles: pend = role_server(pl, a) or []
    if "estacao" in roles: role_station(a)
    if "ferramentas" in roles and pl is not None and a.papel != "servidor-minimo": role_tools(pl, a)
    print("\n✔ Concluído." + (f" {len(pend)} pendência(s) — veja o relatório." if pend else ""))
if __name__ == "__main__": main()
