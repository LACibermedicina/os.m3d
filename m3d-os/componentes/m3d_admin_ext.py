"""OS.m3d.pro - extensões do console: detalhe de estações, usuários, catálogo de apps, artefatos e pacotes por estação."""
import hashlib, io, json, os, re, subprocess, zipfile
HERE = os.path.dirname(os.path.abspath(__file__))
KINDS = ("desktop", "phone", "watch")
PLATS = {"android": ("phone", "watch"), "ios": ("phone", "watch"), "macos": ("desktop",), "linux": ("desktop",)}
DEFAULT_PLAT = {"desktop": "linux", "phone": "android", "watch": "android"}
ID = re.compile(r"^[A-Za-z0-9_.-]{2,64}$")

def manifest(d):
    try: return json.load(open(os.path.join(d, "manifest.json")))
    except Exception: return []

def build_package(S, c, d, platform):
    kind, i = d["kind"], d["id"]
    if platform not in PLATS or kind not in PLATS[platform]: raise ValueError(f"{platform} não suporta {kind}")
    pki = S.PKI_DIR; crt, key = (os.path.join(pki, i + e) for e in (".crt", ".key"))
    if os.path.exists(os.path.join(pki, "ca.key")) and not os.path.exists(crt):
        try: import m3d_pki; m3d_pki.issue_device(pki, i)
        except Exception: raise ValueError("falha ao emitir o certificado do dispositivo")
    look = "phone" if (platform == "ios" and kind == "watch") else kind
    ent = next((e for e in manifest(S.APPS_DIR) if e["platform"] == platform and e["kind"] == look), None)
    ent = ent if ent and os.path.exists(os.path.join(S.APPS_DIR, ent["file"])) else None
    z, have = io.BytesIO(), []
    with zipfile.ZipFile(z, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("provision/m3d.conf", f"SERVER={S.PUBLIC_URL}\nDEVICE_ID={i}\nKIND={kind}\n")
        for src, name in ((os.path.join(pki, "ca.crt"), "ca.crt"), (crt, "device.crt"), (key, "device.key")):
            if os.path.exists(src): zf.write(src, "provision/" + name); have.append(name)
        for f in ("m3d_installer.py", "m3d_agent.py", "m3d_boot_client.py", "m3d_auth.py", "m3d_pki.py", "m3d_run.py", "shell.html"): zf.write(os.path.join(HERE, f), f)
        if ent: zf.write(os.path.join(S.APPS_DIR, ent["file"]), "apps/" + ent["file"]); zf.writestr("apps/manifest.json", json.dumps([ent], indent=1))
        fl = ("--ca provision/ca.crt " if "ca.crt" in have else "") + ("--cert provision/device.crt --key provision/device.key " if "device.key" in have else "")
        zi = zipfile.ZipInfo("instalar.sh"); zi.external_attr = 0o755 << 16
        zf.writestr("instalar.bat", f'@echo off\r\ncd /d "%~dp0"\r\nwhere py >nul 2>nul && (py -3 m3d_installer.py install {kind} --platform {platform} --server "{S.PUBLIC_URL}" --device-id {i} {fl}--apps-dir apps %*) || python m3d_installer.py install {kind} --platform {platform} --server "{S.PUBLIC_URL}" --device-id {i} {fl}--apps-dir apps %*\r\n')
        zf.writestr(zi, f'#!/bin/sh\ncd "$(dirname "$0")"\nexec python3 m3d_installer.py install {kind} --platform {platform} --server "{S.PUBLIC_URL}" --device-id {i} {fl}--apps-dir apps "$@"\n')
        how = {"linux": "sudo sh instalar.sh --disk /dev/sdX      (APAGA o disco USB indicado)", "macos": "sudo sh instalar.sh                    (execute no próprio Mac)",
               "android": "sh instalar.sh --serial SERIAL [--device-owner]   (adb, depuração USB)", "ios": "sh instalar.sh --udid UDID               (libimobiledevice)"}[platform]
        zf.writestr("LEIA-ME.txt", f"OS.m3d.pro - pacote da estação {i} ({kind}, {platform})\nServidor: {S.PUBLIC_URL}\n\nprovision/ contém as credenciais da estação (inclui a chave privada: proteja este arquivo).\n\nInstalar:\n  {how}\n"
            + ("" if ent else f"\nATENÇÃO: o servidor não tem artefato registrado para {platform}/{kind}. Envie em Apps > Artefatos e gere o pacote de novo.\n"))
    return z.getvalue(), f"m3d-{i}-{platform}.zip"

def handle(h, c, m, p, P, t, S):
    """Rotas extras do console. Retorna True se tratou a requisição."""
    ok = lambda o, code=200: (h.send(code, o), True)[1]
    bad = lambda msg, code=400: ok({"error": msg}, code)
    ev = lambda kind, user="", dev="", detail="": S.log(c, kind, user, dev, detail)
    if len(P) < 2: return False
    r = P[1]
    if r == "webconv" and m == "POST":
        import hashlib, m3d_packages as PK, m3d_webconv as WC, secrets as _s
        q = {k: v[0] for k, v in h.q.items()}
        try:
            n = int(h.headers.get("Content-Length") or 0)
            if n <= 0 or n > min(PK.maxup(), WC.MAX_IN): raise ValueError("tamanho inválido (máx. %d MB)" % (min(PK.maxup(), WC.MAX_IN) >> 20))
            h.connection.settimeout(120); left, ch = n, []
            while left:
                b = h.rfile.read(min(1 << 20, left))
                if not b: raise ValueError("upload incompleto")
                ch.append(b); left -= len(b)
            zipb, rep = WC.convert(WC.read_files(b"".join(ch)), {"id": q.get("id"), "name": q.get("name"), "icon": q.get("icon"), "version": q.get("version"), "description": q.get("description"), "kinds": [k for k in q.get("kinds", "").split(",") if k]})
            if q.get("download") == "1": ev("webapp_converted", "", "", f"{rep['manifest']['id']} download por {t['a']}"); h.send(200, None, raw=zipb, ctype="application/zip", fname=rep["manifest"]["id"] + ".m3dapp"); return True
            if not PK.enabled(): return bad("instalação de apps desativada neste servidor (use 'baixar .m3dapp' ou defina M3D_ALLOW_APP_INSTALL=1)", 403)
            sd = os.path.join(PK.base(S), "staging"); os.makedirs(sd, exist_ok=True); tmp = os.path.join(sd, "upload-" + _s.token_hex(6)); open(tmp, "wb").write(zipb)
            try: res = PK.stage(S, c, tmp, hashlib.sha256(zipb).hexdigest())
            finally: os.remove(tmp)
            res["conversao"] = rep; ev("webapp_converted", "", "", f"{rep['manifest']['id']} por {t['a']}"); return ok(res)
        except ValueError as e: return bad(str(e))
    if r == "hub":
        import m3d_hub as HUB
        code, obj = HUB.admin(h, c, m, P, t, S); return ok(obj, code)
    if r == "packages":
        import m3d_packages as PK
        PK.ensure(c)
        try:
            if m == "GET" and len(P) == 2: return ok(PK.listing(S, c))
            if m == "GET" and len(P) == 3 and P[2] == "template":
                data, name = PK.template(h.q.get("kind", ["process"])[0]); h.send(200, None, raw=data, ctype="application/zip", fname=name); return True
            if m == "GET" and len(P) == 4 and P[3] == "logs": return ok({"log": PK.logs(S, c, P[2])})
            if m == "GET" and len(P) == 4 and P[3] == "ui": h.send(200, None, raw=PK.ui(S, c, P[2]).encode(), ctype="text/html; charset=utf-8"); return True
            if m == "POST":
                if not PK.enabled(): return bad("instalação de apps desativada neste servidor (defina M3D_ALLOW_APP_INSTALL=1 e reinicie)", 403)
                if len(P) == 2: return ok(PK.receive_stage(S, c, h, t["a"]))
                if len(P) == 4: return ok(PK.action(S, c, P[2], P[3], h.body(), t["a"]))
        except PK.TooBig as e: return bad(str(e), 413)
        except ValueError as e: return bad(str(e))
    if r == "metrics" and m == "GET": return ok(S.METRICS.snapshot(c))
    if r == "settings":
        lim = {"max_fails": (3, 50), "lockout_s": (60, 86400), "token_ttl": (60, 86400), "session_s": (300, 86400), "offline_cache_h": (0, 720)}
        if m == "GET": return ok({"valores": {k: S.cfg(c, k) for k in lim}, "limites": lim, "info": {"url_publica": S.PUBLIC_URL, "tls": bool(S.CERT), "mtls": bool(S.CA), "admin_allow": [str(n) for n in S.ALLOW], "pacotes": __import__("m3d_packages").caps(), "docs": os.path.isfile(os.path.join(os.environ.get("M3D_DOCS_DIR") or S.HERE, *([] if os.environ.get("M3D_DOCS_DIR") else ["docs"]), "index.html"))}})
        if m == "POST":
            ch = {}
            for k, v in h.body().items():
                if k not in lim or not isinstance(v, int) or isinstance(v, bool) or not lim[k][0] <= v <= lim[k][1]: return bad(f"valor inválido para {k}")
                ch[k] = v
            for k, v in ch.items(): c.execute("INSERT INTO settings VALUES(?,?) ON CONFLICT(k) DO UPDATE SET v=?", (k, str(v), str(v)))
            c.commit(); ev("settings_changed", "", "", t["a"] + ":" + ",".join(f"{k}={v}" for k, v in ch.items())); return ok({"ok": True})
    if r == "apps":
        if m == "GET" and len(P) == 2: return ok([{**dict(x), "kinds": json.loads(x["kinds"])} for x in c.execute("SELECT * FROM apps ORDER BY id")])
        if m == "POST" and len(P) == 2:
            b = h.body(); i = str(b.get("id", "")); ks = [k for k in b.get("kinds", []) if k in KINDS]; nm, ic, ds = str(b.get("name", ""))[:40], str(b.get("icon", "▫️"))[:8], str(b.get("description", ""))[:200]
            if not re.match(r"^[a-z0-9_-]{2,32}$", i) or not nm or not ks: return bad("id (a-z, 0-9, _ -), nome e ao menos um tipo são obrigatórios")
            c.execute("INSERT INTO apps VALUES(?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET name=?,icon=?,kinds=?,description=?", (i, nm, ic, json.dumps(ks), ds, nm, ic, json.dumps(ks), ds)); c.commit(); ev("app_set", "", "", t["a"] + ":" + i); return ok({"ok": True})
        if m == "POST" and len(P) == 4 and P[3] == "delete" and c.execute("SELECT 1 FROM hub_apps WHERE id=?", (P[2],)).fetchone(): return bad("este app está no marketplace: remova-o por lá ou desinstale o pacote", 409)
        if m == "POST" and len(P) == 4 and P[3] == "delete": c.execute("DELETE FROM apps WHERE id=?", (P[2],)); c.commit(); ev("app_deleted", "", "", P[2]); return ok({"ok": True})
    if r == "users" and len(P) >= 3:
        n = P[2]; u = c.execute("SELECT * FROM users WHERE name=?", (n,)).fetchone()
        if not u: return bad("usuário não encontrado", 404)
        if m == "GET" and len(P) == 3: return ok({"name": n, "apps": json.loads(u["apps"]), "theme": u["theme"], "data": json.loads(u["data"]), "devices": [dict(d) for d in c.execute("SELECT * FROM devices WHERE user=?", (n,))]})
        if m == "POST" and len(P) == 4:
            if P[3] == "password":
                pw = str(h.body().get("password", ""))
                if len(pw) < 8: return bad("senha com no mínimo 8 caracteres")
                S.set_user(c, n, pw); ev("password_reset", n, "", t["a"]); return ok({"ok": True})
            if P[3] == "theme":
                th = h.body().get("theme")
                if th not in ("dark", "light"): return bad("tema inválido")
                c.execute("UPDATE users SET theme=? WHERE name=?", (th, n)); c.commit(); return ok({"ok": True})
            if P[3] == "delete":
                c.execute("UPDATE devices SET revoked=1 WHERE user=?", (n,)); c.execute("DELETE FROM users WHERE name=?", (n,)); c.commit(); import m3d_hub as HUB; ev("user_deleted", n, "", f"{t['a']}; saldo encerrado: {HUB.user_deleted(c, n)} TM3D"); return ok({"ok": True})
    if r == "devices":
        if m == "POST" and len(P) == 2:
            b = h.body(); i, k, u = str(b.get("id", "")), b.get("kind"), str(b.get("user", ""))
            if not ID.match(i) or k not in KINDS or not c.execute("SELECT 1 FROM users WHERE name=?", (u,)).fetchone(): return bad("id, tipo e usuário existente são obrigatórios")
            c.execute("INSERT OR IGNORE INTO devices(id,kind,user,version,last_boot) VALUES(?,?,?,?,0)", (i, k, u, "")); c.commit(); ev("device_added", u, i, t["a"]); return ok({"ok": True})
        if len(P) >= 3:
            i = P[2]; d = c.execute("SELECT * FROM devices WHERE id=?", (i,)).fetchone()
            if not d: return bad("estação não encontrada", 404)
            if m == "GET" and len(P) == 3:
                u = c.execute("SELECT * FROM users WHERE name=?", (d["user"],)).fetchone(); cat = S.catalog(c); rows = {x["id"]: x for x in c.execute("SELECT * FROM apps")}
                mine = [a for a in (json.loads(u["apps"]) if u else []) if a in cat]; data = json.loads(u["data"]) if u else {}
                return ok({**dict(d), "apps": [{"id": a, "name": rows[a]["name"], "icon": rows[a]["icon"]} for a in mine if d["kind"] in cat[a]], "apps_nao_suportados": [a for a in mine if d["kind"] not in cat[a]],
                    "dados_usuario": data, "dados_bytes": len(json.dumps(data)), "certificado_emitido": os.path.exists(os.path.join(S.PKI_DIR, i + ".crt")),
                    "eventos": [dict(e) for e in c.execute("SELECT * FROM events WHERE device=? ORDER BY ts DESC LIMIT 50", (i,))]})
            if m == "POST" and len(P) == 4:
                if P[3] == "unrevoke": c.execute("UPDATE devices SET revoked=0 WHERE id=?", (i,)); c.commit(); ev("device_unrevoked", "", i, t["a"]); return ok({"ok": True})
                if P[3] == "delete": c.execute("DELETE FROM devices WHERE id=?", (i,)); c.commit(); ev("device_deleted", "", i, t["a"]); return ok({"ok": True})
                if P[3] == "package":
                    pf = h.body().get("platform") or DEFAULT_PLAT[d["kind"]]
                    try: data, name = build_package(S, c, d, pf)
                    except ValueError as e: return bad(str(e))
                    ev("package_built", d["user"], i, f"{pf} por {t['a']}"); h.send(200, None, raw=data, ctype="application/zip", fname=name); return True
    if r == "artifacts":
        d = S.APPS_DIR
        if m == "GET" and len(P) == 2: return ok(manifest(d))
        if m == "POST" and len(P) == 5 and P[4] == "delete":
            mf = manifest(d); gone = [e for e in mf if e["platform"] == P[2] and e["kind"] == P[3]]
            for e in gone:
                try: os.remove(os.path.join(d, e["file"]))
                except OSError: pass
            json.dump([e for e in mf if e not in gone], open(os.path.join(d, "manifest.json"), "w"), indent=1); ev("artifact_deleted", "", "", f"{P[2]}/{P[3]}"); return ok({"ok": True})
        if m == "POST" and len(P) == 2:
            q = {k: v[0] for k, v in h.q.items()}; pl, kd = q.get("platform"), q.get("kind"); name = os.path.basename(q.get("name", ""))
            if pl not in PLATS or kd not in PLATS[pl] or not re.match(r"^[\w.-]{1,100}$", name): return bad("platform, kind ou nome inválidos")
            n = int(h.headers.get("Content-Length") or 0)
            if n <= 0 or n > S.MAX_UPLOAD: return bad("tamanho inválido (máx. 1 GiB)", 413)
            os.makedirs(d, exist_ok=True); tmp = os.path.join(d, name + ".part"); sha, left = hashlib.sha256(), n; h.connection.settimeout(300)
            with open(tmp, "wb") as f:
                while left:
                    ch = h.rfile.read(min(1 << 20, left))
                    if not ch: break
                    f.write(ch); sha.update(ch); left -= len(ch)
            if left: os.remove(tmp); return bad("upload incompleto")
            os.replace(tmp, os.path.join(d, name))
            mf = [e for e in manifest(d) if not (e["platform"] == pl and e["kind"] == kd)]
            mf.append(dict(platform=pl, kind=kd, file=name, sha256=sha.hexdigest(), package=q.get("package", "pro.m3d.shell"), version=q.get("version", "0.2.0")))
            json.dump(mf, open(os.path.join(d, "manifest.json"), "w"), indent=1); ev("artifact_uploaded", "", "", f"{pl}/{kd}/{name}"); return ok({"ok": True, "sha256": sha.hexdigest()})
    return False
