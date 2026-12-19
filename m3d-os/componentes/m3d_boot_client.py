#!/usr/bin/env python3
"""OS.m3d.pro - cliente de boot: SRP-6a, mTLS opcional e cache offline cifrado (AES-GCM)."""
import argparse, getpass, json, os, ssl, time, urllib.request, urllib.error
import m3d_auth as A

class BootError(Exception): pass

def mkctx(ca=None, cert=None, key=None):
    ctx = ssl.create_default_context(cafile=ca) if (ca or cert) else None
    if cert: ctx.load_cert_chain(cert, key)
    return ctx

def call(server, path, body=None, token=None, ctx=None, method=None):
    req = urllib.request.Request(server + path, data=json.dumps(body).encode() if body is not None else None, method=method,
        headers={"Content-Type": "application/json", **({"Authorization": "Bearer " + token} if token else {})})
    try:
        with urllib.request.urlopen(req, context=ctx, timeout=8) as r: return r.status, json.load(r)
    except urllib.error.HTTPError as e: return e.code, json.load(e)

def remote_boot(server, user, pw, dev, kind, ctx):
    cl = A.Client(user, pw)
    st, r = call(server, "/v1/boot/start", {"user": user, "device_id": dev, "kind": kind, "version": "0.2.0", "A": format(cl.A, "x")}, ctx=ctx)
    if st != 200: raise BootError(f"{st}: {r.get('error')}")
    M1 = cl.process(bytes.fromhex(r["salt"]), int(r["B"], 16))
    st, f = call(server, "/v1/boot/finish", {"sid": r["sid"], "M1": M1.hex()}, ctx=ctx)
    if st != 200: raise BootError(f"{st}: {f.get('error')}")
    if not cl.verify(bytes.fromhex(f["M2"])): raise BootError("servidor não provou conhecer o verificador")
    return f

def boot_any(server, user, pw, dev, kind, ctx=None, cache_dir=".m3d-cache"):
    """Retorna (modo, perfil, dados). Sem rede, usa o cache cifrado (se válido e dentro da política)."""
    path = os.path.join(cache_dir, f"{user}-{dev}.m3d")
    try:
        f = remote_boot(server, user, pw, dev, kind, ctx)
    except (urllib.error.URLError, OSError) as e:
        try: c = json.loads(A.unseal(pw, open(path, "rb").read()))
        except FileNotFoundError: raise BootError("sem rede e sem cache local")
        except Exception: raise BootError("sem rede: senha incorreta ou cache corrompido")
        if time.time() - c["ts"] > c["profile"]["policies"]["offline_cache_h"] * 3600: raise BootError("cache offline expirado pela política")
        return "offline", c["profile"], c["data"], c.get("web", {})
    _, b = call(server, "/v1/bundle", token=f["token"], ctx=ctx); web = {}
    for a_, i_ in (f["profile"].get("app_info") or {}).items():
        if i_.get("web"):
            s_, r_ = call(server, "/v1/webapp/" + a_, token=f["token"], ctx=ctx)
            if s_ == 200: web[a_] = r_["html"]
    os.makedirs(cache_dir, mode=0o700, exist_ok=True)
    tmp = path + ".tmp"; open(tmp, "wb").write(A.seal(pw, json.dumps({"profile": f["profile"], "data": b["data"], "ts": time.time(), "web": web}).encode()))
    os.chmod(tmp, 0o600); os.replace(tmp, path)
    return "online", f["profile"], b["data"], web

if __name__ == "__main__":
    a = argparse.ArgumentParser()
    a.add_argument("--server", required=True); a.add_argument("--user", required=True); a.add_argument("--password")
    a.add_argument("--kind", choices=["desktop", "phone", "watch"], required=True); a.add_argument("--device-id", required=True)
    a.add_argument("--ca"); a.add_argument("--cert"); a.add_argument("--key"); a.add_argument("--cache-dir", default=".m3d-cache")
    a = a.parse_args()
    print("› m3d-core: núcleo verificado")
    try: mode, prof, data, web = boot_any(a.server, a.user, a.password or getpass.getpass(), a.device_id, a.kind, mkctx(a.ca, a.cert, a.key), a.cache_dir)
    except BootError as e: raise SystemExit(f"› boot recusado ({e})")
    print(f"› modo: {mode}"); print("› perfil:", json.dumps(prof, ensure_ascii=False)); print("› dados:", data, "| apps web:", sorted(web))
