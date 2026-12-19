#!/usr/bin/env python3
"""OS.m3d.pro - apps e módulos instaláveis pelo web admin (formato .m3dapp: .zip ou .tar.gz com m3dapp.json).
Tipos: service (roda no servidor: process | docker | pm2), client (app do catálogo das estações), module (janela no console, em iframe isolado).
Desativado por padrão: defina M3D_ALLOW_APP_INSTALL=1 (executa código de administradores no servidor)."""
import hashlib, json, os, re, secrets, shutil, signal, stat, subprocess, tarfile, time, zipfile

ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{1,31}$"); ENV_RE = re.compile(r"^[A-Z_][A-Z0-9_]{0,63}$"); VER_RE = re.compile(r"^[A-Za-z0-9._-]{1,32}$")
IMG_RE = re.compile(r"^[a-z0-9][a-z0-9._/-]{0,100}(:[A-Za-z0-9._-]{1,64})?$"); REL_RE = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_./-]{0,150}$")
KINDS = ("desktop", "phone", "watch"); TYPES = ("service", "client", "module"); RUNTIMES = ("process", "docker", "pm2"); PROCS = {}
class TooBig(ValueError): pass
def enabled(): return os.environ.get("M3D_ALLOW_APP_INSTALL") == "1"
def caps(): return {"ativado": enabled(), "docker": bool(shutil.which("docker")), "pm2": bool(shutil.which("pm2")), "max_mb": maxup() >> 20}
def maxup(): return int(float(os.environ.get("M3D_PKG_MAX_MB", "200")) * 1048576)
def base(S):
    d = os.environ.get("M3D_SVC_DIR") or os.path.join(os.path.dirname(os.path.abspath(S.DB)), "services"); os.makedirs(d, exist_ok=True); return d
def ensure(c): c.execute("CREATE TABLE IF NOT EXISTS packages(id TEXT PRIMARY KEY, name TEXT, version TEXT, type TEXT, runtime TEXT, installed REAL, pid INTEGER DEFAULT 0, autostart INTEGER DEFAULT 0, manifest TEXT)"); c.commit()
def safe_rel(p): return isinstance(p, str) and bool(REL_RE.match(p)) and ".." not in p.split("/")
def norm_name(n):
    if "\\" in n or n.startswith("/") or ":" in n or "\x00" in n or len(n) > 200: return None
    parts = [x for x in n.split("/") if x not in ("", ".")]
    return None if not parts or ".." in parts else "/".join(parts)
def env_ok(e): return e is None or (isinstance(e, dict) and len(e) <= 50 and all(ENV_RE.match(str(k)) and isinstance(v, str) and len(v) <= 500 for k, v in e.items()))
def port_ok(p): return isinstance(p, int) and not isinstance(p, bool) and 1024 <= p <= 65535

def validate(m):
    E, W, g = [], [], m.get
    if g("schema") != 1: E.append("schema deve ser 1")
    if not ID_RE.match(str(g("id", ""))): E.append("id inválido (a-z, 0-9 e hífen; 2 a 32 caracteres)")
    for k, mx in (("name", 60), ("version", 32)):
        if not (isinstance(g(k), str) and 0 < len(g(k)) <= mx): E.append(f"{k} é obrigatório (até {mx} caracteres)")
    if isinstance(g("version"), str) and not VER_RE.match(g("version")): E.append("version só aceita letras, números, ponto, hífen e sublinhado")
    for k, mx in (("description", 200), ("icon", 8)):
        if g(k) is not None and not (isinstance(g(k), str) and len(g(k)) <= mx): E.append(f"{k} deve ter até {mx} caracteres")
    t, ks, rt = g("type"), g("kinds"), g("runtime")
    if t not in TYPES: E.append("type deve ser service, client ou module")
    if ks is not None and (not isinstance(ks, list) or not ks or any(k not in KINDS for k in ks)): E.append("kinds deve listar desktop, phone e/ou watch")
    if t == "client" and not ks: E.append("o tipo client exige kinds")
    if g("web") is not None:
        if not (t == "client" and isinstance(g("web"), str) and g("web").startswith("app/") and g("web").endswith(".html") and safe_rel(g("web"))): E.append("web só vale em type client e deve ser um caminho app/....html")
        else: W.append("O app web roda no navegador da estação, em um iframe isolado (sandbox).")
    if t == "module" and not safe_rel(g("ui") or "ui/index.html"): E.append("ui inválido")
    if t == "service":
        if rt not in RUNTIMES: E.append("runtime deve ser process, docker ou pm2")
        if rt == "process":
            p = g("process") if isinstance(g("process"), dict) else {}; cmd = p.get("cmd")
            if not (isinstance(cmd, list) and cmd and all(isinstance(x, str) and 0 < len(x) <= 300 for x in cmd)): E.append("process.cmd deve ser uma lista de textos")
            elif ("/" in cmd[0] or "\\" in cmd[0]) and not (cmd[0].startswith("app/") and safe_rel(cmd[0])): E.append("process.cmd[0]: use um nome simples (python3, node) ou um caminho app/...")
            if p.get("cwd") is not None and not safe_rel(p["cwd"]): E.append("process.cwd inválido")
            if p.get("port") is not None and not port_ok(p["port"]): E.append("process.port deve estar entre 1024 e 65535")
            if not env_ok(p.get("env")): E.append("process.env inválido"); W.append("O runtime process executa com os privilégios do servidor, sem isolamento. Prefira docker para código de terceiros.")
        if rt == "docker":
            d = g("docker") if isinstance(g("docker"), dict) else {}; img, bld = d.get("image"), d.get("build")
            if bool(img) == bool(bld): E.append("docker: informe image OU build")
            if img and not (isinstance(img, str) and IMG_RE.match(img)): E.append("docker.image inválida")
            if img: W.append("Imagem externa do Docker: ela será baixada do registro configurado no servidor.")
            if bld and not safe_rel(bld): E.append("docker.build inválido")
            for pp in d.get("ports", []) if isinstance(d.get("ports", []), list) else [None]:
                mt = re.fullmatch(r"(\d{4,5}):(\d{1,5})", pp) if isinstance(pp, str) else None
                if not (mt and 1024 <= int(mt[1]) <= 65535 and 1 <= int(mt[2]) <= 65535): E.append("docker.ports: use HOST:CONTAINER com HOST de 1024 a 65535 (publicado só em 127.0.0.1)")
            if not env_ok(d.get("env")): E.append("docker.env inválido")
            if d.get("memory") is not None and not (isinstance(d["memory"], str) and re.fullmatch(r"\d{2,4}[mg]", d["memory"]) and int(d["memory"][:-1]) * (1024 if d["memory"][-1] == "g" else 1) <= 2048): E.append("docker.memory: até 2g (ex.: 256m)")
            if d.get("cpus") is not None and not (isinstance(d["cpus"], (int, float)) and 0.1 <= d["cpus"] <= 2): E.append("docker.cpus: entre 0.1 e 2")
        if rt == "pm2":
            p = g("pm2") if isinstance(g("pm2"), dict) else {}
            if not (safe_rel(p.get("script")) and p["script"].startswith("app/")): E.append("pm2.script deve ser um caminho app/...")
            if not (isinstance(p.get("args", []), list) and all(isinstance(x, str) and len(x) <= 300 for x in p.get("args", []))): E.append("pm2.args inválido")
            if not (isinstance(p.get("instances", 1), int) and 1 <= p.get("instances", 1) <= 4): E.append("pm2.instances: de 1 a 4")
            if p.get("port") is not None and not port_ok(p["port"]): E.append("pm2.port deve estar entre 1024 e 65535")
            if not env_ok(p.get("env")): E.append("pm2.env inválido"); W.append("O PM2 executa com os privilégios do servidor, sem isolamento.")
    h = g("hub")
    if h is not None:
        if not isinstance(h, dict): E.append("hub deve ser um objeto")
        else:
            num = lambda k: isinstance(h.get(k, 0), int) and not isinstance(h.get(k, 0), bool) and 0 <= h.get(k, 0) <= 10**6
            if h.get("subdomain") is not None and not re.match(r"^[a-z0-9]([a-z0-9-]{0,30}[a-z0-9])?$", str(h["subdomain"])): E.append("hub.subdomain inválido (a-z, 0-9 e hífen)")
            if not num("price") or not num("spend_limit"): E.append("hub.price e hub.spend_limit: inteiros de 0 a 1000000 (TM3D)")
            if h.get("billing", "free") not in ("free", "once", "monthly"): E.append("hub.billing deve ser free, once ou monthly")
            elif h.get("billing", "free") != "free" and not h.get("price"): E.append("hub.price é obrigatório em once e monthly")
            for k, mx in (("category", 30), ("tagline", 120)):
                if h.get(k) is not None and not (isinstance(h[k], str) and len(h[k]) <= mx): E.append(f"hub.{k} deve ter até {mx} caracteres")
    return E, W

def read_archive(path):
    ents = []
    if zipfile.is_zipfile(path):
        z = zipfile.ZipFile(path)
        for i in z.infolist():
            if i.is_dir(): continue
            if stat.S_ISLNK((i.external_attr >> 16) & 0xFFFF): raise ValueError("links simbólicos não são permitidos: " + i.filename)
            ents.append([i.filename, (i.external_attr >> 16) & 0xFFFF, i.file_size, (lambda i=i: z.open(i))])
    elif tarfile.is_tarfile(path):
        t = tarfile.open(path)
        for mb in t.getmembers():
            if mb.isdir(): continue
            if not mb.isreg(): raise ValueError("somente arquivos e pastas são permitidos: " + mb.name)
            ents.append([mb.name, mb.mode, mb.size, (lambda mb=mb: t.extractfile(mb))])
    else: raise ValueError("formato inválido: envie um .zip ou .tar.gz")
    if not ents: raise ValueError("pacote vazio")
    if len(ents) > 5000: raise ValueError("arquivos demais (máx. 5000)")
    for e in ents:
        n = norm_name(e[0])
        if not n: raise ValueError("caminho inválido no pacote: " + e[0])
        e[0] = n
    if not any(e[0] == "m3dapp.json" for e in ents):
        tops = {e[0].split("/")[0] for e in ents}
        if len(tops) == 1 and any(e[0] == next(iter(tops)) + "/m3dapp.json" for e in ents):
            p = next(iter(tops)) + "/"
            for e in ents: e[0] = e[0][len(p):]
    for e in ents:
        if not (e[0].split("/")[0] in ("app", "ui") or e[0] == "m3dapp.json" or re.match(r"^(README|LICENSE)[A-Za-z0-9._-]*$", e[0])): raise ValueError("entrada fora de m3dapp.json, app/ e ui/: " + e[0])
    if len({e[0] for e in ents}) != len(ents): raise ValueError("nomes duplicados no pacote")
    if sum(e[2] for e in ents) > 500 << 20: raise ValueError("conteúdo descompactado grande demais (máx. 500 MB)")
    return ents

def stage(S, c, path, sha):
    ents = read_archive(path); by = {e[0]: e for e in ents}
    if "m3dapp.json" not in by: raise ValueError("m3dapp.json não encontrado na raiz do pacote")
    if by["m3dapp.json"][2] > 65536: raise ValueError("m3dapp.json grande demais")
    try:
        with by["m3dapp.json"][3]() as f: m = json.load(f)
    except Exception: raise ValueError("m3dapp.json não é um JSON válido")
    if not isinstance(m, dict): raise ValueError("m3dapp.json deve ser um objeto")
    errs, warns = validate(m); t, rt = m.get("type"), m.get("runtime")
    if not errs:
        if t == "module":
            ui = m.get("ui") or "ui/index.html"
            if ui not in by: errs.append("arquivo de interface não encontrado: " + ui)
            elif by[ui][2] > 512 << 10: errs.append("a interface do módulo deve ter até 512 KB")
        if t == "client" and m.get("web"):
            if m["web"] not in by: errs.append("arquivo web não encontrado: " + m["web"])
            elif by[m["web"]][2] > 2 << 20: errs.append("o app web deve ter até 2 MB (use o conversor para embutir os arquivos)")
        if t == "service" and rt == "docker" and m["docker"].get("build") and m["docker"]["build"] + "/Dockerfile" not in by: errs.append("Dockerfile não encontrado em docker.build")
        if t == "service" and rt == "process" and m["process"]["cmd"][0].startswith("app/") and m["process"]["cmd"][0] not in by: errs.append("executável não encontrado: " + m["process"]["cmd"][0])
        if t == "service" and rt == "pm2" and m["pm2"]["script"] not in by: errs.append("script não encontrado: " + m["pm2"]["script"])
    if errs: raise ValueError("manifesto inválido: " + "; ".join(errs))
    ensure(c); exists = c.execute("SELECT 1 FROM packages WHERE id=?", (m["id"],)).fetchone() is not None
    if m.get("kinds") and not exists and c.execute("SELECT 1 FROM apps WHERE id=?", (m["id"],)).fetchone(): raise ValueError("já existe um app do catálogo com este id")
    sd = os.path.join(base(S), "staging"); os.makedirs(sd, exist_ok=True)
    for x in os.listdir(sd):
        p = os.path.join(sd, x)
        if time.time() - os.path.getmtime(p) > 3600: shutil.rmtree(p, ignore_errors=True) if os.path.isdir(p) else os.remove(p)
    token = secrets.token_hex(8); dst = os.path.join(sd, token); os.makedirs(dst); total = 0
    for n, mode, sz, rd in ents:
        out = os.path.join(dst, *n.split("/")); os.makedirs(os.path.dirname(out), exist_ok=True)
        with rd() as src, open(out, "wb") as f:
            while True:
                ch = src.read(1 << 20)
                if not ch: break
                total += len(ch)
                if total > 500 << 20: shutil.rmtree(dst, ignore_errors=True); raise ValueError("conteúdo descompactado grande demais")
                f.write(ch)
        os.chmod(out, 0o755 if (mode & 0o111 and n.startswith("app/")) else 0o644)
    json.dump({"manifest": m, "sha256": sha}, open(os.path.join(dst, "_meta.json"), "w"))
    return {"token": token, "manifest": m, "files": len(ents), "bytes": total, "sha256": sha, "warnings": warns, "replaces": exists}

def receive_stage(S, c, h, actor):
    n = int(h.headers.get("Content-Length") or 0)
    if n <= 0 or n > maxup(): raise TooBig("tamanho inválido (máx. %d MB)" % (maxup() >> 20))
    sd = os.path.join(base(S), "staging"); os.makedirs(sd, exist_ok=True); tmp = os.path.join(sd, "upload-" + secrets.token_hex(6)); sha, left = hashlib.sha256(), n; h.connection.settimeout(300)
    with open(tmp, "wb") as f:
        while left:
            ch = h.rfile.read(min(1 << 20, left))
            if not ch: break
            f.write(ch); sha.update(ch); left -= len(ch)
    try:
        if left: raise ValueError("upload incompleto")
        r = stage(S, c, tmp, sha.hexdigest()); S.log(c, "pkg_staged", "", "", f"{r['manifest']['id']} {r['manifest']['version']} sha256={r['sha256'][:12]} por {actor}"); return r
    finally:
        try: os.remove(tmp)
        except OSError: pass

# ---------- execução ----------
def cli_env(S, i):
    e = {"PATH": os.environ.get("PATH", ""), "HOME": os.path.join(base(S), "data", i), "PM2_HOME": os.path.join(base(S), "pm2")}
    if os.name == "nt": e["SYSTEMROOT"] = os.environ.get("SYSTEMROOT", "")
    return e
def sh(cmd, env, timeout=30):
    try: return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, env=env, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired) as ex: return subprocess.CompletedProcess(cmd, 127, "", str(ex))
def need(cmd, env, ignore=False, timeout=600):
    r = sh(cmd, env, timeout)
    if r.returncode and not ignore: raise ValueError(f"{cmd[0]} falhou: {(r.stderr or r.stdout).strip()[:300]}")
    return r
def docker_cmds(i, m, ad, dd, pas=()):
    d = m["docker"]; name = "m3d-" + i; img = d.get("image") or f"m3d-{i}:{m['version']}"; out = []
    if d.get("build"): out.append((["docker", "build", "-t", img, os.path.join(ad, *d["build"].split("/"))], False))
    run_ = ["docker", "run", "-d", "--name", name, "--restart", "unless-stopped", "--memory", d.get("memory", "512m"), "--cpus", str(d.get("cpus", 1)), "--cap-drop", "ALL", "--security-opt", "no-new-privileges"]
    for pp in d.get("ports", []): h_, c_ = pp.split(":"); run_ += ["-p", f"127.0.0.1:{h_}:{c_}"]
    for k, v in (d.get("env") or {}).items(): run_ += ["-e", f"{k}={v}"]
    for k in pas: run_ += ["-e", k]      # sem valor: o docker lê do ambiente, e a chave não aparece na lista de processos
    if d.get("data"): run_ += ["-v", f"{dd}:/data"]
    return out + [(["docker", "rm", "-f", name], True), (run_ + [img], False)]
def pm2_cmds(i, m, ad):
    p = m["pm2"]; c = ["pm2", "start", os.path.join(ad, *p["script"].split("/")), "--name", "m3d-" + i, "--cwd", os.path.join(ad, "app"), "--time"]
    if p.get("instances", 1) > 1: c += ["-i", str(p["instances"])]
    if p.get("args"): c += ["--"] + list(p["args"])
    return [(["pm2", "delete", "m3d-" + i], True), (c, False), (["pm2", "save"], True)]
def pid_alive(pid):
    try: os.kill(pid, 0); return True
    except OSError: return False
def alive(i, pid):
    pr = PROCS.get(i)
    return pr.poll() is None if pr else bool(pid) and pid_alive(pid)
def row(c, i):
    ensure(c); r = c.execute("SELECT * FROM packages WHERE id=?", (i,)).fetchone()
    if not r: raise ValueError("app não instalado")
    return r
def status(S, i, r, m):
    if m["type"] != "service": return "instalado"
    rt, env = m["runtime"], cli_env(S, i)
    if rt == "process": return "running" if alive(i, r["pid"]) else "stopped"
    if not shutil.which(rt): return rt + " indisponível"
    if rt == "docker": o = sh(["docker", "inspect", "-f", "{{.State.Status}}", "m3d-" + i], env); return "running" if o.returncode == 0 and o.stdout.strip() == "running" else "stopped"
    try: return "running" if any(x.get("name") == "m3d-" + i and x.get("pm2_env", {}).get("status") == "online" for x in json.loads(sh(["pm2", "jlist"], env).stdout or "[]")) else "stopped"
    except ValueError: return "stopped"
def kill_pid(i, pid):
    pr = PROCS.pop(i, None)
    try:
        if os.name == "nt": subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True)
        else:
            os.killpg(os.getpgid(pid), signal.SIGTERM)
            for _ in range(50):
                if (pr.poll() is not None) if pr else not pid_alive(pid): break
                time.sleep(0.1)
            else: os.killpg(os.getpgid(pid), signal.SIGKILL)
    except (ProcessLookupError, PermissionError, OSError): pass
    if pr:
        try: pr.wait(timeout=5)
        except Exception: pass
def start_app(S, c, i, actor="sistema"):
    r = row(c, i); m = json.loads(r["manifest"])
    if m["type"] != "service": raise ValueError("somente apps do tipo service têm processo")
    stop(S, c, i, quiet=True); ad, dd = os.path.join(base(S), "apps", i), os.path.join(base(S), "data", i); os.makedirs(dd, exist_ok=True)
    lg = os.path.join(base(S), "logs", i + ".log"); os.makedirs(os.path.dirname(lg), exist_ok=True); env = {**cli_env(S, i), "M3D_APP_ID": i, "M3D_APP_DATA": dd}; rt = m["runtime"]; import m3d_hub as HUB; hub = HUB.env_for(i, rt == "docker"); env.update(hub)
    if rt == "process":
        p = m["process"]; cmd = list(p["cmd"])
        if cmd[0].startswith("app/"): cmd[0] = os.path.join(ad, *cmd[0].split("/"))
        e = {**env, **(p.get("env") or {})}
        if p.get("port"): e["PORT"] = str(p["port"])
        kw = {"creationflags": 0x00000200} if os.name == "nt" else {"start_new_session": True}
        try: pr = subprocess.Popen(cmd, cwd=os.path.join(ad, *(p.get("cwd") or "app").split("/")), env=e, stdin=subprocess.DEVNULL, stdout=open(lg, "ab"), stderr=subprocess.STDOUT, **kw)
        except OSError as ex: raise ValueError("não foi possível iniciar: " + str(ex))
        PROCS[i] = pr; c.execute("UPDATE packages SET pid=? WHERE id=?", (pr.pid, i))
    else:
        if not shutil.which(rt): raise ValueError(f"{rt} não está instalado no servidor")
        if rt == "pm2": e = {**env, **(m["pm2"].get("env") or {}), **({"PORT": str(m["pm2"]["port"])} if m["pm2"].get("port") else {})}; os.makedirs(e["PM2_HOME"], exist_ok=True)
        else: e = env
        for cmd, ign in (docker_cmds(i, m, ad, dd, ("M3D_APP_ID", *hub)) if rt == "docker" else pm2_cmds(i, m, ad)): need(cmd, e, ign)
    c.execute("UPDATE packages SET autostart=1 WHERE id=?", (i,)); c.commit(); S.log(c, "pkg_started", "", "", f"{i} por {actor}"); time.sleep(0.3)
    return status(S, i, row(c, i), m)
def stop(S, c, i, quiet=False, actor="sistema"):
    r = row(c, i); m = json.loads(r["manifest"])
    if m["type"] == "service":
        rt, env = m["runtime"], cli_env(S, i)
        if rt == "process" and r["pid"]: kill_pid(i, r["pid"])
        elif rt == "docker": sh(["docker", "rm", "-f", "m3d-" + i], env)
        elif rt == "pm2": sh(["pm2", "delete", "m3d-" + i], env); sh(["pm2", "save"], env)
    c.execute("UPDATE packages SET pid=0" + ("" if quiet else ", autostart=0") + " WHERE id=?", (i,)); c.commit()
    if not quiet: S.log(c, "pkg_stopped", "", "", f"{i} por {actor}")
    return "stopped"
def install(S, c, token, start, actor):
    if not re.fullmatch(r"[0-9a-f]{16}", str(token)): raise ValueError("token inválido")
    sd = os.path.join(base(S), "staging", token)
    try: meta = json.load(open(os.path.join(sd, "_meta.json")))
    except Exception: raise ValueError("pacote pendente não encontrado (envie de novo)")
    m = meta["manifest"]; i = m["id"]; ensure(c); dest = os.path.join(base(S), "apps", i)
    if os.path.isdir(dest):
        try: stop(S, c, i, quiet=True)
        except ValueError: pass
        shutil.rmtree(dest)
    os.makedirs(os.path.dirname(dest), exist_ok=True); os.remove(os.path.join(sd, "_meta.json")); shutil.move(sd, dest); os.makedirs(os.path.join(base(S), "data", i), exist_ok=True)
    a = (i, m["name"], m["version"], m["type"], m.get("runtime"), time.time(), json.dumps(m))
    c.execute("INSERT INTO packages(id,name,version,type,runtime,installed,pid,autostart,manifest) VALUES(?,?,?,?,?,?,0,0,?) ON CONFLICT(id) DO UPDATE SET name=?,version=?,type=?,runtime=?,installed=?,manifest=?", a + a[1:])
    if m.get("kinds"):
        v = (m["name"], m.get("icon") or "🧩", json.dumps(m["kinds"]), m.get("description") or ""); c.execute("INSERT INTO apps VALUES(?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET name=?,icon=?,kinds=?,description=?", (i,) + v + v)
    import m3d_hub as HUB; HUB.on_package(c, m)
    c.commit(); S.log(c, "pkg_installed", "", "", f"{i} {m['version']} por {actor}"); out = {"ok": True, "id": i}
    if start and m["type"] == "service": out["estado"] = start_app(S, c, i, actor)
    return out
def uninstall(S, c, i, purge, actor):
    r = row(c, i); m = json.loads(r["manifest"]); stop(S, c, i, quiet=True); shutil.rmtree(os.path.join(base(S), "apps", i), ignore_errors=True)
    if purge: shutil.rmtree(os.path.join(base(S), "data", i), ignore_errors=True)
    if m.get("runtime") == "docker": sh(["docker", "rmi", f"m3d-{i}:{m['version']}"], cli_env(S, i))
    c.execute("DELETE FROM packages WHERE id=?", (i,))
    if m.get("kinds"): c.execute("DELETE FROM apps WHERE id=?", (i,))
    import m3d_hub as HUB; HUB.on_package_removed(c, i)
    c.commit(); S.log(c, "pkg_uninstalled", "", "", f"{i} por {actor}"); return {"ok": True}
def action(S, c, key, verb, body, actor):
    if verb == "install": return install(S, c, key, bool(body.get("start")), actor)
    if not ID_RE.match(key): raise ValueError("id inválido")
    if verb == "start": return {"estado": start_app(S, c, key, actor)}
    if verb == "stop": return {"estado": stop(S, c, key, actor=actor)}
    if verb == "restart": stop(S, c, key, quiet=True); return {"estado": start_app(S, c, key, actor)}
    if verb == "uninstall": return uninstall(S, c, key, bool(body.get("purge")), actor)
    raise ValueError("ação desconhecida")
def web_ids(c):
    ensure(c); out = set()
    for r in c.execute("SELECT id, manifest FROM packages WHERE type='client'").fetchall():
        try:
            if json.loads(r["manifest"]).get("web"): out.add(r["id"])
        except ValueError: pass
    return out
def web_html(S, c, i):
    r = c.execute("SELECT manifest FROM packages WHERE id=? AND type='client'", (i,)).fetchone() if ensure(c) is None else None
    if not r: return None
    w = json.loads(r["manifest"]).get("web")
    if not w: return None
    try: return open(os.path.join(base(S), "apps", i, *w.split("/")), encoding="utf-8").read()
    except OSError: return None
def listing(S, c):
    ensure(c); out = []
    for r in c.execute("SELECT * FROM packages ORDER BY id").fetchall():
        m = json.loads(r["manifest"]); out.append({"id": r["id"], "name": r["name"], "version": r["version"], "type": r["type"], "runtime": r["runtime"], "icon": m.get("icon"), "status": status(S, r["id"], r, m), "autostart": bool(r["autostart"]), "installed": r["installed"], "ports": (m.get("process") or m.get("pm2") or {}).get("port") or (m.get("docker") or {}).get("ports")})
    return {**caps(), "itens": out}
def logs(S, c, i, n=200):
    r = row(c, i); m = json.loads(r["manifest"]); env = cli_env(S, i)
    if m["type"] != "service": return "(este item não tem processo)"
    if m["runtime"] == "process":
        p = os.path.join(base(S), "logs", i + ".log")
        try: return b"".join(open(p, "rb").readlines()[-n:]).decode("utf-8", "replace")
        except OSError: return "(sem logs)"
    o = sh(["docker", "logs", "--tail", str(n), "m3d-" + i] if m["runtime"] == "docker" else ["pm2", "logs", "m3d-" + i, "--nostream", "--lines", str(n), "--raw"], env)
    return (o.stdout + o.stderr)[-20000:] or "(sem logs)"
def ui(S, c, i):
    r = row(c, i); m = json.loads(r["manifest"])
    if m["type"] != "module": raise ValueError("este item não é um módulo")
    return open(os.path.join(base(S), "apps", i, *(m.get("ui") or "ui/index.html").split("/")), encoding="utf-8").read()
def resume(S):
    if not enabled(): return
    c = S.db(); ensure(c)
    for r in c.execute("SELECT * FROM packages WHERE autostart=1").fetchall():
        try:
            m = json.loads(r["manifest"])
            if m["type"] == "service" and status(S, r["id"], r, m) != "running": start_app(S, c, r["id"], "boot")
        except Exception as e: S.log(c, "pkg_error", "", "", f"{r['id']}: {e}"[:200])
    c.close()

# ---------- pacotes base para download ----------
README = """# Formato .m3dapp (OS.m3d.pro)

Um pacote é um .zip ou .tar.gz com:
  m3dapp.json     manifesto (obrigatório, na raiz)
  app/            arquivos do serviço (código, Dockerfile, scripts)
  ui/index.html   somente módulos: janela exibida no console (iframe isolado, 512 KB no máximo)

Campos do manifesto
  schema       1
  id           a-z, 0-9 e hífen (2 a 32)             name, version, description, icon
  type         service | client | module
  kinds        desktop/phone/watch: registra o app no catálogo das estações (obrigatório em client)
  autostart    true: o servidor volta a iniciar o app quando reiniciar
  hub          {subdomain, price, billing: free|once|monthly, category, tagline, spend_limit}: sugestões para o marketplace (TM3D)

type service (roda no servidor), runtime:
  process  {cmd:[nome, args...], cwd:'app', port, env:{}}      cmd[0]: nome simples (python3, node) ou app/arquivo
  docker   {image | build:'app', ports:['9302:8080'], env:{}, data:true, memory:'256m', cpus:0.5}
           portas publicadas só em 127.0.0.1; --cap-drop ALL; no-new-privileges; data:true monta a pasta de dados em /data
  pm2      {script:'app/index.js', args:[], env:{}, port, instances:1}

O app recebe: PORT (se declarada), M3D_APP_ID, M3D_APP_DATA (pasta que sobrevive a atualizações), M3D_HUB_API e M3D_APP_KEY (carteira TM3D).
Regras: sem links simbólicos, sem caminhos fora de app/ e ui/, até 5000 arquivos e 500 MB descompactado.
Segurança: instalar um app executa código no servidor. Só instale pacotes de origem confiável; para código de terceiros use docker.
"""
def template(kind):
    import io
    py = ('import os, http.server\nclass H(http.server.BaseHTTPRequestHandler):\n    def do_GET(self):\n        b = b"ok" if self.path == "/health" else ("%s (app %s)" % (os.environ.get("MENSAGEM", "ola"), os.environ.get("M3D_APP_ID"))).encode()\n'
          '        self.send_response(200); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)\nhttp.server.HTTPServer((os.environ.get("BIND", "127.0.0.1"), int(os.environ.get("PORT", "9301"))), H).serve_forever()\n')
    js = 'const http = require("http");\nhttp.createServer((q, r) => r.end(q.url === "/health" ? "ok" : (process.env.MENSAGEM || "ola") + " (app " + process.env.M3D_APP_ID + ")")).listen(+process.env.PORT || 9303, "127.0.0.1");\n'
    base_ = {"schema": 1, "version": "1.0.0", "icon": "👋", "autostart": True}
    T = {"process": ({**base_, "id": "ola-servico", "name": "Olá Serviço", "description": "Serviço HTTP de exemplo (Python).", "type": "service", "runtime": "process", "process": {"cmd": ["python3", "server.py"], "cwd": "app", "port": 9301, "env": {"MENSAGEM": "Olá do OS.m3d.pro"}}}, {"app/server.py": py}),
         "docker": ({**base_, "id": "ola-docker", "name": "Olá Docker", "description": "Serviço de exemplo em contêiner.", "type": "service", "runtime": "docker", "docker": {"build": "app", "ports": ["9302:8080"], "env": {"MENSAGEM": "Olá do Docker", "BIND": "0.0.0.0", "PORT": "8080"}, "data": True, "memory": "256m", "cpus": 0.5}},
                    {"app/server.py": py, "app/Dockerfile": 'FROM python:3.12-slim\nWORKDIR /srv\nCOPY server.py .\nUSER 10001\nEXPOSE 8080\nCMD ["python", "server.py"]\n'}),
         "pm2": ({**base_, "id": "ola-pm2", "name": "Olá PM2", "description": "Serviço Node de exemplo gerenciado pelo PM2.", "type": "service", "runtime": "pm2", "pm2": {"script": "app/index.js", "args": [], "env": {"MENSAGEM": "Olá do PM2"}, "port": 9303, "instances": 1}}, {"app/index.js": js}),
         "module": ({"schema": 1, "id": "ola-modulo", "name": "Olá Módulo", "version": "1.0.0", "icon": "🧩", "description": "Janela de exemplo no console.", "type": "module", "ui": "ui/index.html"},
                    {"ui/index.html": '<!doctype html><meta charset="utf-8"><body style="font-family:system-ui;padding:16px"><h2>🧩 Olá, módulo!</h2><p>Esta janela roda isolada (iframe sandbox, sem acesso ao console).</p><button onclick="document.getElementById(\'n\').textContent=++window.c||(window.c=1)">Clique</button> <b id="n"></b></body>\n'}),
         "client": ({"schema": 1, "id": "ola-app", "name": "Olá App", "version": "1.0.0", "icon": "📱", "description": "App de catálogo para as estações.", "type": "client", "kinds": ["desktop", "phone"]}, {})}
    if kind not in T: raise ValueError("modelo desconhecido: " + kind)
    m, files = T[kind]; z = io.BytesIO()
    with zipfile.ZipFile(z, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("m3dapp.json", json.dumps(m, indent=2, ensure_ascii=False) + "\n"); zf.writestr("README.md", README)
        for n, t in files.items(): zf.writestr(n, t)
    return z.getvalue(), f"m3dapp-modelo-{kind}.zip"
