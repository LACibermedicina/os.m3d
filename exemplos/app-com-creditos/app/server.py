"""Exemplo de app do hub: usa a identidade, a carteira TM3D e o cofre de dados do usuário. Só biblioteca padrão."""
import html, json, os, secrets, urllib.error, urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs
API, KEY, APP = os.environ["M3D_HUB_API"], os.environ["M3D_APP_KEY"], os.environ["M3D_APP_ID"]; CUSTO = 2

def hub(token, path, method="GET", body=None):
    r = urllib.request.Request(API + "/app/v1/" + path, method=method, data=json.dumps(body).encode() if body is not None else None,
        headers={"Authorization": "Bearer " + KEY, "X-M3D-App": APP, "X-M3D-Token": token, "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(r, timeout=10) as x: return x.status, json.load(x)
    except urllib.error.HTTPError as e: return e.code, json.load(e)

class App(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def page(self, aviso="", erro=False):
        t = self.headers.get("X-M3D-Token", ""); st, me = hub(t, "me")
        if st != 200: return self.reply(401, "Abra este app pelo painel do hub.")
        lista = hub(t, "data")[1]["data"].get("orcamentos", []); e = html.escape
        linhas = "".join(f"<tr><td>{e(o['peca'])}</td><td>{o['gramas']:g} g</td><td>{o['horas']:g} h</td><td><b>R$ {o['preco']:.2f}</b></td></tr>" for o in reversed(lista))
        self.reply(200, f"""<!doctype html><html lang="pt-BR"><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>Orçador 3D</title>
<style>body{{font:15px/1.5 system-ui;margin:0;padding:20px;background:#fff;color:#1b1f4b;max-width:640px}}input,button{{font:inherit;padding:8px 10px;border:2px solid #1b1f4b;border-radius:8px}}label{{display:inline-block;margin:0 10px 12px 0}}label span{{display:block;font-size:13px}}button{{background:#ffd23f;font-weight:700;cursor:pointer}}table{{width:100%;border-collapse:collapse;margin-top:16px}}td{{padding:6px;border-bottom:1px solid #ccd}}.a{{color:#12703a}}.e{{color:#b42318}}</style>
<h1 style="font-size:22px;margin:0">Orçador 3D</h1><p>{e(me['user'])}, você tem <b>{me['balance']} TM3D</b>. Salvar um orçamento usa {CUSTO}.</p>
<form method="post"><input type="hidden" name="key" value="{secrets.token_hex(12)}"><label><span>Peça</span><input name="peca" required maxlength="60"></label><label><span>Material (g)</span><input name="gramas" type="number" min="1" max="50000" step="0.1" required></label><label><span>Impressão (h)</span><input name="horas" type="number" min="0.1" max="2000" step="0.1" required></label><button>Calcular e salvar</button></form>
<p class="{'e' if erro else 'a'}" role="status">{e(aviso)}</p><table>{linhas}</table><script>parent!==window&&parent.postMessage({{m3d:1,type:"balance"}},"*")</script>""")
    def reply(self, code, text):
        b = text.encode(); self.send_response(code); self.send_header("Content-Type", "text/html; charset=utf-8"); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
    def do_GET(self): self.reply(200, "ok") if self.path == "/health" else self.page()
    def do_POST(self):
        f = {k: v[0] for k, v in parse_qs(self.rfile.read(min(int(self.headers.get("Content-Length") or 0), 10000)).decode()).items()}; t = self.headers.get("X-M3D-Token", "")
        try: g, h, peca, key = float(f["gramas"]), float(f["horas"]), f["peca"][:60], f["key"]; assert 0 < g <= 50000 and 0 < h <= 2000
        except Exception: return self.page("Confira os valores informados.", True)
        st, r = hub(t, "charge", "POST", {"amount": CUSTO, "memo": "Orçamento: " + peca, "key": key})      # a mesma key nunca cobra duas vezes
        if st != 200: return self.page("Não foi possível cobrar: " + r.get("error", ""), True)
        if not r["repetida"]:
            d = hub(t, "data")[1]["data"]; d["orcamentos"] = (d.get("orcamentos", []) + [{"peca": peca, "gramas": g, "horas": h, "preco": round((g * 0.12 + h * 3.5) * 1.4, 2)}])[-100:]; hub(t, "data", "PUT", {"data": d})
        self.page("Orçamento salvo.")
ThreadingHTTPServer(("127.0.0.1", int(os.environ["PORT"])), App).serve_forever()
