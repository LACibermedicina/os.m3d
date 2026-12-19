#!/usr/bin/env python3
"""OS.m3d.pro - agente do dispositivo: tela de login -> boot remoto -> m3d-shell. Escuta só em 127.0.0.1."""
import argparse, json, os, shutil, subprocess
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import m3d_boot_client as C

ap = argparse.ArgumentParser()
ap.add_argument("--server", required=True); ap.add_argument("--device-id", required=True)
ap.add_argument("--kind", default="desktop", choices=["desktop", "phone", "watch"])
ap.add_argument("--ca"); ap.add_argument("--cert"); ap.add_argument("--key")
ap.add_argument("--cache-dir", default="/var/lib/m3d"); ap.add_argument("--port", type=int, default=7777); ap.add_argument("--kiosk", action="store_true")
a = ap.parse_args(); ctx = C.mkctx(a.ca, a.cert, a.key); ST = {"authed": False, "kind": a.kind}; WEB = {}
HERE = os.path.dirname(os.path.abspath(__file__))

class H(BaseHTTPRequestHandler):
    def log_message(self, *x): pass
    def out(self, code, obj=None, raw=None):
        b = raw if raw is not None else json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code); self.send_header("Content-Type", "text/html; charset=utf-8" if raw else "application/json")
        self.send_header("Content-Length", str(len(b))); self.send_header("Cache-Control", "no-store"); self.end_headers(); self.wfile.write(b)
    def do_GET(self):
        if self.path == "/": return self.out(200, raw=open(os.path.join(HERE, "shell.html"), "rb").read())
        if self.path == "/state": return self.out(200, ST)
        if self.path.startswith("/webapp/"):
            h = WEB.get(self.path[8:])
            return self.out(404, {"error": "app web não carregado"}) if h is None else self.out(200, raw=h.encode())
        self.out(404, {"error": "não encontrado"})
    def do_POST(self):
        if self.path == "/logout": WEB.clear(); ST.clear(); ST.update(authed=False, kind=a.kind); return self.out(200, {"ok": True})
        if self.path != "/login": return self.out(404, {"error": "não encontrado"})
        try: b = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)))
        except Exception: return self.out(400, {"error": "requisição inválida"})
        try:
            mode, prof, data, web = C.boot_any(a.server, str(b.get("user")), str(b.get("password")), a.device_id, a.kind, ctx, a.cache_dir)
            WEB.clear(); WEB.update(web); ST.update(authed=True, mode=mode, profile=prof, data=data); self.out(200, {"ok": True})
        except C.BootError as e: self.out(401, {"error": str(e)})
        except Exception: self.out(502, {"error": "falha no boot"})

if __name__ == "__main__":
    url = f"http://127.0.0.1:{a.port}"
    if a.kiosk:
        for cmd in (["cage", "--", "cog", url], ["chromium", "--kiosk", url], ["firefox", "--kiosk", url]):
            if shutil.which(cmd[0]): subprocess.Popen(cmd); break
    ThreadingHTTPServer(("127.0.0.1", a.port), H).serve_forever()
