#!/usr/bin/env python3
"""OS.m3d.pro - instalador por cabo (Android, Apple e Linux) com catálogo de apps verificado por SHA-256.
  apps add/list : registra e lista os artefatos (APK, IPA, PKG, imagem) em apps/manifest.json
  detect        : lista Android/Wear OS (adb), iPhone/iPad (libimobiledevice) e discos USB
  install       : --platform android (phone/watch) | ios (phone/watch) | macos (desktop, local) | linux (desktop, USB)
Uso: m3d_installer.py apps add ... | detect | install {desktop,phone,watch} --platform P [opções]"""
import argparse, hashlib, json, os, platform, shutil, subprocess, sys, tempfile

BS = 4 * 1024 * 1024
def die(m): sys.exit("✖ " + m)
def run(cmd, check=True):
    r = subprocess.run(cmd, capture_output=True, text=True)
    if check and r.returncode: die(f"falhou: {' '.join(cmd)}\n{r.stderr.strip() or r.stdout.strip()}")
    return r

# ---------- detecção ----------
def adb_devices():
    if not shutil.which("adb"): return []
    return [{"serial": p[0], "info": " ".join(p[2:])} for p in (l.split() for l in run(["adb", "devices", "-l"]).stdout.splitlines()[1:]) if len(p) > 1 and p[1] == "device"]
def adb_kind(serial):
    c = run(["adb", "-s", serial, "shell", "getprop", "ro.build.characteristics"]).stdout
    return "watch" if "watch" in c else "phone"
def _mounts(n): return ([n["mountpoints"]] if False else [m for m in (n.get("mountpoints") or []) if m]) + [m for c in n.get("children", []) for m in _mounts(c)]
def usb_disks():
    if not shutil.which("lsblk"): return []
    j = json.loads(run(["lsblk", "-J", "-b", "-o", "NAME,PATH,SIZE,TYPE,TRAN,MODEL,MOUNTPOINTS"]).stdout)
    return [{"path": d["path"], "size": int(d["size"]), "model": (d.get("model") or "").strip(), "tran": d.get("tran"), "type": d["type"], "mounts": _mounts(d)} for d in j["blockdevices"]]
def safe_disk(d):
    """Só aceita discos USB, sem nenhuma partição montada."""
    if d["type"] != "disk": return "não é um disco"
    if d["tran"] != "usb": return "não é um dispositivo USB (proteção contra apagar o disco do sistema)"
    if d["mounts"]: return "possui partições montadas (" + ", ".join(d["mounts"]) + "); desmonte antes"
    return None

# ---------- provisão ----------
def make_bundle(a, out):
    os.makedirs(out, exist_ok=True); cert, key = a.cert, a.key
    if not cert and a.pki_dir:
        import m3d_pki; m3d_pki.issue_device(a.pki_dir, a.device_id)
        cert, key = f"{a.pki_dir}/{a.device_id}.crt", f"{a.pki_dir}/{a.device_id}.key"
    open(os.path.join(out, "m3d.conf"), "w").write(f"SERVER={a.server}\nDEVICE_ID={a.device_id}\nKIND={a.target}\n")
    for src, name in ((a.ca, "ca.crt"), (cert, "device.crt"), (key, "device.key")):
        if src: shutil.copy(src, os.path.join(out, name))
    if os.path.exists(os.path.join(out, "device.key")): os.chmod(os.path.join(out, "device.key"), 0o600)
    return out

# ---------- desktop ----------
def sha256_file(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        while c := f.read(BS): h.update(c)
    return h.hexdigest()
def write_image(image, target):
    size, want = os.path.getsize(image), sha256_file(image)
    if os.path.exists(image + ".sha256") and open(image + ".sha256").read().split()[0] != want: die("checksum da imagem não confere com o arquivo .sha256")
    with open(image, "rb") as s, open(target, "r+b" if os.path.exists(target) else "wb") as d:
        done = 0
        while c := s.read(BS):
            d.write(c); done += len(c); print(f"\r  gravando {done*100//size}%", end="", flush=True)
        d.flush(); os.fsync(d.fileno())
        try: os.posix_fadvise(d.fileno(), 0, 0, os.POSIX_FADV_DONTNEED)
        except Exception: pass
    print(); h, left = hashlib.sha256(), size
    with open(target, "rb") as t:
        while left and (c := t.read(min(BS, left))): h.update(c); left -= len(c)
    if h.hexdigest() != want: die("verificação falhou: o conteúdo gravado difere da imagem")
    print("  ✔ verificação SHA-256 OK")
def inject_desktop(disk, bundle):
    run(["partprobe", disk], check=False); run(["udevadm", "settle"], check=False)
    p = run(["blkid", "-L", "M3DCONF"], check=False).stdout.strip()
    if not p: print(f"! partição M3DCONF não encontrada; provisão salva em {bundle} (copie para a partição de configuração)"); return
    mnt = tempfile.mkdtemp(); run(["mount", p, mnt])
    try:
        for f in os.listdir(bundle): shutil.copy(os.path.join(bundle, f), mnt)
        os.sync(); print(f"  ✔ provisão copiada para {p}")
    finally: run(["umount", mnt])

# ---------- android / wear os ----------
def install_android(a, bundle, apk, pkg):
    kind = adb_kind(a.serial)
    if kind != a.target: die(f"o dispositivo {a.serial} é um {kind}, mas você pediu {a.target}")
    adb = ["adb", "-s", a.serial]
    steps = [(adb + ["install", "-r", "-g", apk], "instalando o m3d-shell"), (adb + ["shell", "rm", "-rf", "/data/local/tmp/m3d"], None),
             (adb + ["push", bundle, "/data/local/tmp/m3d"], "enviando a provisão (credenciais e certificados)")]
    if a.device_owner: steps.append((adb + ["shell", "dpm", "set-device-owner", f"{pkg}/.AdminReceiver"], "definindo modo dedicado (device owner)"))
    steps.append((adb + ["shell", "monkey", "-p", pkg, "-c", "android.intent.category.LAUNCHER", "1"], "iniciando o m3d-shell"))
    for cmd, msg in steps:
        if msg: print("  ›", msg)
        run(cmd)
    print("  ✔ concluído")


def ios_devices():
    if not shutil.which("idevice_id"): return []
    r = []
    for u in run(["idevice_id", "-l"]).stdout.split():
        g = lambda k: run(["ideviceinfo", "-u", u, "-k", k], check=False).stdout.strip()
        r.append({"udid": u, "type": g("ProductType"), "name": g("DeviceName")})
    return r

def install_ios(a, bundle, ipa, pkg):
    if a.udid not in [d["udid"] for d in ios_devices()]: die("iPhone/iPad não encontrado (confie neste computador no aparelho e tente de novo)")
    print("  › instalando o m3d-shell (IPA assinada)"); run(["ideviceinstaller", "-u", a.udid, "-i", ipa])
    mnt = tempfile.mkdtemp(); print("  › enviando a provisão pelo compartilhamento de arquivos do app")
    r = run(["ifuse", "--udid", a.udid, "--documents", pkg, mnt], check=False)
    if r.returncode: print(f"! provisão NÃO enviada (o app precisa habilitar compartilhamento de arquivos). Bundle em {bundle}"); return
    try: shutil.copytree(bundle, os.path.join(mnt, "m3d-provision"), dirs_exist_ok=True)
    finally: run(["fusermount" if shutil.which("fusermount") else "umount", "-u" if shutil.which("fusermount") else mnt, mnt] if shutil.which("fusermount") else ["umount", mnt], check=False)
    print("  ✔ concluído. Abra o m3d-shell no aparelho."); 
    if a.target == "watch": print("  ℹ Apple Watch: o app do relógio vem embutido no iPhone pareado; ative-o no app Watch do iPhone.")
    print("  ℹ Modo dedicado (Acesso Guiado/Single App) exige aparelho supervisionado e MDM; o instalador não faz isso.")

def install_macos(a, bundle, pkgfile):
    if (os.environ.get("M3D_TEST_OS") or platform.system()) != "Darwin": die("a instalação em macOS é feita no próprio Mac (execute o instalador nele)")
    if os.geteuid() != 0: die("execute com sudo")
    print("  › instalando o pacote"); run(["installer", "-pkg", pkgfile, "-target", "/"])
    d = a.macos_support_dir; os.makedirs(d, exist_ok=True)
    for f in os.listdir(bundle): shutil.copy(os.path.join(bundle, f), d)
    if os.path.exists(os.path.join(d, "device.key")): os.chmod(os.path.join(d, "device.key"), 0o600)
    print(f"  ✔ concluído; provisão em {d}")

# ---------- catálogo de apps ----------
HERE = os.path.dirname(os.path.abspath(__file__)); APPS = os.path.join(HERE, "apps")
def load_cat(d): p = os.path.join(d, "manifest.json"); return json.load(open(p)) if os.path.exists(p) else []
def cat_add(d, plat, kind, f, pkg, ver):
    os.makedirs(d, exist_ok=True); dst = os.path.join(d, os.path.basename(f)); shutil.copy(f, dst)
    m = [e for e in load_cat(d) if not (e["platform"] == plat and e["kind"] == kind)]
    m.append(dict(platform=plat, kind=kind, file=os.path.basename(f), sha256=sha256_file(dst), package=pkg, version=ver))
    json.dump(m, open(os.path.join(d, "manifest.json"), "w"), indent=1)
def pick(d, plat, kind):
    e = next((x for x in load_cat(d) if x["platform"] == plat and x["kind"] == kind), None)
    if not e: die(f"o catálogo não tem app para {plat}/{kind} (use 'apps add')")
    p = os.path.join(d, e["file"])
    if not os.path.isfile(p) or sha256_file(p) != e["sha256"]: die("artefato ausente ou adulterado: SHA-256 não confere com o catálogo")
    return e, p

def confirm(a, what):
    if a.dry_run: print("(simulação) nada será alterado:", what); sys.exit(0)
    if a.yes: return
    if input(f"{what}\nDigite INSTALAR para continuar: ") != "INSTALAR": die("cancelado")

VALID = {("linux", "desktop"), ("macos", "desktop"), ("android", "phone"), ("android", "watch"), ("ios", "phone"), ("ios", "watch")}
def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter); sp = ap.add_subparsers(dest="cmd", required=True)
    sp.add_parser("detect", help="lista dispositivos conectados por cabo")
    ap_ = sp.add_parser("apps"); ap_.add_argument("action", choices=["add", "list"]); ap_.add_argument("--platform", choices=["android", "ios", "macos", "linux"])
    ap_.add_argument("--kind", choices=["desktop", "phone", "watch"]); ap_.add_argument("--file"); ap_.add_argument("--package", default="pro.m3d.shell"); ap_.add_argument("--version", default="0.2.0"); ap_.add_argument("--apps-dir", default=APPS)
    i = sp.add_parser("install"); i.add_argument("target", choices=["desktop", "phone", "watch"]); i.add_argument("--platform", choices=["android", "ios", "macos", "linux"])
    for f in ("--disk", "--serial", "--udid", "--server", "--device-id", "--ca", "--cert", "--key", "--pki-dir"): i.add_argument(f)
    i.add_argument("--apps-dir", default=APPS); i.add_argument("--device-owner", action="store_true"); i.add_argument("--yes", action="store_true"); i.add_argument("--dry-run", action="store_true")
    i.add_argument("--macos-support-dir", default="/Library/Application Support/OS.m3d.pro")
    a = ap.parse_args()
    if a.cmd == "apps":
        if a.action == "add":
            if not (a.platform and a.kind and a.file and os.path.isfile(a.file)): die("apps add exige --platform, --kind e --file (existente)")
            cat_add(a.apps_dir, a.platform, a.kind, a.file, a.package, a.version); print("✔ registrado")
        for e in load_cat(a.apps_dir): print(f"  {e['platform']:<8}{e['kind']:<8}{e['version']:<8}{e['file']:<24}{e['sha256'][:12]}…")
        return
    if a.cmd == "detect":
        print("Android/Wear OS (adb):"); [print(f"  {d['serial']:<18} {adb_kind(d['serial']):<6} {d['info']}") for d in adb_devices()] or print("  (nenhum)")
        print("iPhone/iPad (libimobiledevice):"); [print(f"  {d['udid']:<26} {d['type']:<12} {d['name']}") for d in ios_devices()] or print("  (nenhum)")
        print("Discos USB:"); [print(f"  {d['path']:<12} {d['size']//10**9:>4} GB  {d['model']:<20} {safe_disk(d) or 'seguro para gravar'}") for d in usb_disks() if d["tran"] == "usb"] or print("  (nenhum)")
        return
    plat = a.platform or ("linux" if a.target == "desktop" else "android")
    if (plat, a.target) not in VALID: die(f"combinação não suportada: {plat}/{a.target}")
    if not (a.server and a.device_id): die("--server e --device-id são obrigatórios")
    e, art = pick(a.apps_dir, plat, "phone" if (plat == "ios" and a.target == "watch") else a.target)
    if plat == "linux":
        if not a.disk: die("linux/desktop exige --disk")
        isfile = os.path.isfile(a.disk) or not os.path.exists(a.disk)
        if not isfile:
            d = next((x for x in usb_disks() if x["path"] == a.disk), None)
            if not d: die(f"{a.disk} não é um disco conhecido")
            if (r := safe_disk(d)): die(f"{a.disk}: {r}")
            if d["size"] < os.path.getsize(art): die("disco menor que a imagem")
        confirm(a, f"APAGAR {a.disk} e gravar {e['file']} v{e['version']} (provisão para {a.device_id})")
        bundle = make_bundle(a, f"provision-{a.device_id}"); write_image(art, a.disk)
        if not isfile: inject_desktop(a.disk, bundle)
        else: print(f"  (alvo é arquivo: provisão em {bundle})")
    elif plat == "macos":
        confirm(a, f"Instalar {e['file']} v{e['version']} neste Mac (provisão para {a.device_id})"); install_macos(a, make_bundle(a, tempfile.mkdtemp()), art)
    elif plat == "ios":
        if not a.udid: die("ios exige --udid (veja 'detect')")
        if not shutil.which("ideviceinstaller"): die("ideviceinstaller/libimobiledevice não encontrados")
        confirm(a, f"Instalar {e['file']} v{e['version']} em {a.udid} ({a.target}), provisão para {a.device_id}"); install_ios(a, make_bundle(a, tempfile.mkdtemp()), art, e["package"])
    else:
        if not a.serial: die("android exige --serial (veja 'detect')")
        if not shutil.which("adb"): die("adb não encontrado (instale o Android platform-tools)")
        if a.serial not in [d["serial"] for d in adb_devices()]: die("dispositivo não encontrado/autorizado no adb")
        confirm(a, f"Instalar {e['file']} v{e['version']} em {a.serial} ({a.target}), provisão para {a.device_id}")
        install_android(a, make_bundle(a, tempfile.mkdtemp()), art, e["package"])
if __name__ == "__main__": main()
