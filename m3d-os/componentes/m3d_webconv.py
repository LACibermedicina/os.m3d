#!/usr/bin/env python3
"""OS.m3d.pro - conversor de web apps standalone em pacote .m3dapp (app de estação).
Entrada: um .html, uma pasta, um .zip ou .tar.gz com index.html + arquivos. Saída: .m3dapp (type client + web) com um único HTML autocontido.
Uso (linha de comando): m3d_webconv.py ENTRADA --id meu-app --name "Meu App" [--icon 📘] [--kinds desktop,phone] [--version 1.0.0] [-o saida.m3dapp]"""
import argparse, base64, io, json, os, posixpath, re, sys, tarfile, zipfile

MAX_OUT, MAX_IN = 2 << 20, 30 << 20
ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{1,31}$"); KINDS = ("desktop", "phone", "watch")
EXTERNAL = re.compile(r"^(?:[a-z][a-z0-9+.-]*:)?//|^(?:data|mailto|javascript|about|blob):|^#", re.I)
MIME = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".gif": "image/gif", ".webp": "image/webp", ".svg": "image/svg+xml", ".ico": "image/x-icon", ".woff": "font/woff", ".woff2": "font/woff2", ".ttf": "font/ttf", ".otf": "font/otf", ".mp3": "audio/mpeg", ".ogg": "audio/ogg", ".wav": "audio/wav", ".mp4": "video/mp4", ".webm": "video/webm", ".json": "application/json", ".css": "text/css", ".js": "text/javascript"}

def _norm(n):
    n = n.replace("\\", "/")
    if n.startswith("/") or "\x00" in n or re.match(r"^[A-Za-z]:", n): return None
    p = posixpath.normpath(n)
    return None if p.startswith("..") or p in (".", "") else p

def read_files(data):
    """Bytes de um .html, .zip ou .tar.gz -> {caminho: bytes}."""
    files, total = {}, 0
    def add(name, rd):
        nonlocal total
        n = _norm(name)
        if not n: raise ValueError("caminho inválido no arquivo: " + name)
        b = rd(); total += len(b)
        if total > MAX_IN: raise ValueError("o conteúdo de entrada passa de %d MB" % (MAX_IN >> 20))
        files[n] = b
    bio = io.BytesIO(data)
    if zipfile.is_zipfile(bio):
        z = zipfile.ZipFile(bio)
        for i in z.infolist():
            if i.is_dir(): continue
            if ((i.external_attr >> 16) & 0o170000) == 0o120000: raise ValueError("links simbólicos não são permitidos: " + i.filename)
            if i.file_size > MAX_IN: raise ValueError("arquivo grande demais: " + i.filename)
            add(i.filename, lambda i=i: z.read(i))
    else:
        try: t = tarfile.open(fileobj=io.BytesIO(data), mode="r:*")
        except tarfile.TarError: t = None
        if t:
            for m in t.getmembers():
                if m.isdir(): continue
                if not m.isreg(): raise ValueError("somente arquivos e pastas são permitidos: " + m.name)
                add(m.name, lambda m=m: t.extractfile(m).read())
        else: files["index.html"] = data; total = len(data)
    if not files: raise ValueError("entrada vazia")
    if len(files) > 2000: raise ValueError("arquivos demais (máx. 2000)")
    return files

def read_dir(path):
    out, total = {}, 0
    for d, _, fs in os.walk(path):
        for f in fs:
            p = os.path.join(d, f)
            if os.path.islink(p): continue
            b = open(p, "rb").read(); total += len(b)
            if total > MAX_IN: raise ValueError("pasta grande demais")
            out[os.path.relpath(p, path).replace(os.sep, "/")] = b
    return out

def find_index(files):
    if "index.html" in files: return "index.html", files
    tops = {n.split("/")[0] for n in files if "/" in n}
    if len(tops) == 1 and next(iter(tops)) + "/index.html" in files:
        p = next(iter(tops)) + "/"; return "index.html", {n[len(p):]: b for n, b in files.items() if n.startswith(p)}
    htmls = [n for n in files if n.lower().endswith(".html") and "/" not in n]
    if len(htmls) == 1: return htmls[0], files
    raise ValueError("index.html não encontrado (envie um HTML único ou uma pasta com index.html na raiz)")

def convert(files, meta):
    i = str(meta.get("id", "")); kinds = [k for k in (meta.get("kinds") or []) if k in KINDS]
    if not ID_RE.match(i): raise ValueError("id inválido (a-z, 0-9 e hífen; 2 a 32 caracteres)")
    if not str(meta.get("name", "")).strip(): raise ValueError("informe o nome do app")
    if not kinds: raise ValueError("escolha ao menos um tipo de estação (desktop, phone, watch)")
    idx, files = find_index(files); rep = {"inlined": [], "externos": [], "ausentes": [], "avisos": []}
    def ref(r, cur):
        r = r.strip().split("#")[0].split("?")[0]
        if not r: return ("skip",)
        if EXTERNAL.match(r): return ("skip",) if re.match(r"^(?:data|mailto|javascript|about|blob):|^#", r, re.I) else ("ext", r)
        p = _norm(posixpath.join(cur, r))
        return ("local", p, files[p]) if p and p in files else ("missing", r)
    def uri(p, b): return "data:%s;base64,%s" % (MIME.get(posixpath.splitext(p)[1].lower(), "application/octet-stream"), base64.b64encode(b).decode())
    def note(k, r):
        if k[0] == "local": rep["inlined"].append(k[1])
        elif k[0] == "ext": rep["externos"].append(k[1])
        elif k[0] == "missing": rep["ausentes"].append(r)
    def css(t, cur, depth=0):
        def imp(m):
            k = ref(m.group(1), cur)
            if k[0] == "local" and depth < 3: rep["inlined"].append(k[1]); return css(k[2].decode("utf-8", "replace"), posixpath.dirname(k[1]), depth + 1)
            note(k, m.group(1)); return m.group(0)
        t = re.sub(r"@import\s+(?:url\(\s*)?['\"]?([^'\")\s;]+)['\"]?\s*\)?[^;]*;", imp, t)
        def u(m):
            k = ref(m.group(2), cur); note(k, m.group(2))
            return "url(%s)" % uri(k[1], k[2]) if k[0] == "local" else m.group(0)
        return re.sub(r"url\(\s*(['\"]?)([^'\")]+)\1\s*\)", u, t)
    def attr(tag, n):
        m = re.search(r"\b%s\s*=\s*(?:\"([^\"]*)\"|'([^']*)')" % n, tag, re.I)
        return None if not m else (m.group(1) if m.group(1) is not None else m.group(2))
    def setattr_(tag, n, v): return re.sub(r"(\b%s\s*=\s*)(?:\"[^\"]*\"|'[^']*')" % n, lambda m: m.group(1) + '"' + v + '"', tag, count=1, flags=re.I)
    cur = posixpath.dirname(idx); html = files[idx].decode("utf-8", "replace")
    html = re.sub(r"<style\b([^>]*)>(.*?)</style>", lambda m: "<style%s>%s</style>" % (m.group(1), css(m.group(2), cur)), html, flags=re.I | re.S)
    def link(m):
        tag = m.group(0); rel = (attr(tag, "rel") or "").lower(); h = attr(tag, "href")
        if not h: return tag
        k = ref(h, cur)
        if "stylesheet" in rel:
            if k[0] == "local": rep["inlined"].append(k[1]); return "<style>" + css(k[2].decode("utf-8", "replace"), posixpath.dirname(k[1])) + "</style>"
            note(k, h); return tag
        if k[0] == "local": rep["inlined"].append(k[1]); return setattr_(tag, "href", uri(k[1], k[2]))
        note(k, h); return tag
    html = re.sub(r"<link\b[^>]*>", link, html, flags=re.I)
    def script(m):
        a, body = m.group(1), m.group(2); s = attr("<x " + a + ">", "src")
        if s is None: return m.group(0)
        k = ref(s, cur)
        if k[0] == "local":
            rep["inlined"].append(k[1]); a2 = re.sub(r"\s*\bsrc\s*=\s*(?:\"[^\"]*\"|'[^']*')", "", a, count=1, flags=re.I)
            return "<script%s>%s</script>" % (a2, k[2].decode("utf-8", "replace").replace("</script", "<\\/script"))
        note(k, s); return m.group(0)
    html = re.sub(r"<script\b([^>]*)>(.*?)</script>", script, html, flags=re.I | re.S)
    def media(m):
        tag = m.group(0)
        for n in ("src", "poster"):
            v = attr(tag, n)
            if v:
                k = ref(v, cur); note(k, v)
                if k[0] == "local": tag = setattr_(tag, n, uri(k[1], k[2]))
        if attr(tag, "srcset"): rep["avisos"].append("srcset não é convertido; use src")
        return tag
    html = re.sub(r"<(?:img|source|video|audio|track|input)\b[^>]*>", media, html, flags=re.I)
    html = re.sub(r"\bstyle\s*=\s*\"([^\"]*url\([^\"]*)\"", lambda m: 'style="%s"' % css(m.group(1), cur), html, flags=re.I)
    pages = {h for h in re.findall(r"<a\b[^>]*\bhref\s*=\s*[\"']([^\"'#][^\"']*)", html, re.I) if not EXTERNAL.match(h) and h.lower().split("?")[0].endswith(".html")}
    if pages: rep["avisos"].append("links para outras páginas HTML não funcionam (app de página única): " + ", ".join(sorted(pages)))
    if re.search(r"<base\b", html, re.I): rep["avisos"].append("a tag <base> pode quebrar os recursos embutidos")
    if re.search(r"serviceWorker", html): rep["avisos"].append("service workers não funcionam no sandbox da estação")
    if re.search(r"indexedDB|document\.cookie", html): rep["avisos"].append("IndexedDB e cookies não funcionam no sandbox; use localStorage (a estação persiste por usuário)")
    if rep["externos"]: rep["avisos"].append("recursos externos exigem internet na estação (e podem ser bloqueados): " + ", ".join(sorted(set(rep["externos"]))[:6]))
    if rep["ausentes"]: rep["avisos"].append("arquivos referenciados e não encontrados: " + ", ".join(sorted(set(rep["ausentes"]))[:6]))
    rep["inlined"] = sorted(set(rep["inlined"])); rep["externos"] = sorted(set(rep["externos"])); rep["ausentes"] = sorted(set(rep["ausentes"]))
    out = html.encode("utf-8"); rep["bytes"] = len(out)
    if len(out) > MAX_OUT: raise ValueError("o app convertido tem %d KB e passa do limite de %d MB: reduza imagens, fontes ou mídia" % (len(out) // 1024, MAX_OUT >> 20))
    m = {"schema": 1, "id": i, "name": str(meta["name"]).strip()[:60], "version": str(meta.get("version") or "1.0.0")[:32], "icon": str(meta.get("icon") or "🌐")[:8], "description": str(meta.get("description") or "")[:200], "type": "client", "kinds": kinds, "web": "app/index.html"}
    z = io.BytesIO()
    with zipfile.ZipFile(z, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("m3dapp.json", json.dumps(m, indent=2, ensure_ascii=False) + "\n"); zf.writestr("app/index.html", out)
        zf.writestr("README.md", "# %s\n\nWeb app convertido para o OS.m3d.pro (type client + web).\nO app roda em um iframe isolado na estação; localStorage é persistido por usuário.\n" % m["name"])
    rep["manifest"] = m; return z.getvalue(), rep

if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("entrada"); ap.add_argument("--id", required=True); ap.add_argument("--name", required=True); ap.add_argument("--icon", default="🌐"); ap.add_argument("--kinds", default="desktop,phone")
    ap.add_argument("--version", default="1.0.0"); ap.add_argument("--descricao", default=""); ap.add_argument("-o", "--saida")
    a = ap.parse_args()
    try:
        files = read_dir(a.entrada) if os.path.isdir(a.entrada) else read_files(open(a.entrada, "rb").read())
        z, rep = convert(files, {"id": a.id, "name": a.name, "icon": a.icon, "kinds": a.kinds.split(","), "version": a.version, "description": a.descricao})
    except (ValueError, OSError) as e: sys.exit("✖ " + str(e))
    out = a.saida or a.id + ".m3dapp"; open(out, "wb").write(z)
    print(f"✔ {out} ({len(z)//1024} KB; HTML final {rep['bytes']//1024} KB)"); print("  incluídos:", ", ".join(rep["inlined"]) or "(nenhum arquivo externo)")
    for w in rep["avisos"]: print("  ⚠", w)
