"""Asset pass 4: the CC0 characters (Quaternius Animated Men/Women via public Google Drive, itch.io Universal Base
Characters with backoff) and the CC0 sound-effect packs, vendored into the repo. Idempotent and polite to servers.

usage: python3 studio/assets4.py [assets-dir] [vendor-dir]
"""
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.parse
import urllib.request
import zipfile
from http.cookiejar import CookieJar
from pathlib import Path

A = Path(sys.argv[1] if len(sys.argv) > 1 else "assets")
V = Path(sys.argv[2] if len(sys.argv) > 2 else "vendor")
Path("reports").mkdir(exist_ok=True)
UA = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64; rv:120.0) Gecko/20100101 Firefox/120.0", "Accept": "*/*"}
REP = {}


def fetch(url, headers=None, timeout=90, opener=None, data=None, retries=4):
    for k in range(retries):
        try:
            h = dict(UA)
            h.update(headers or {})
            op = opener.open if opener else urllib.request.urlopen
            with op(urllib.request.Request(url, headers=h, data=data), timeout=timeout) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            if e.code == 429 and k < retries - 1:
                time.sleep(20 * (k + 1))
                continue
            raise
    raise RuntimeError("retries exhausted")


def download(url, dest, opener=None, cap=400_000_000):
    dest.parent.mkdir(parents=True, exist_ok=True)
    op = opener.open if opener else urllib.request.urlopen
    n = 0
    with op(urllib.request.Request(url, headers=UA), timeout=300) as r, open(dest, "wb") as f:
        while True:
            b = r.read(1 << 20)
            if not b:
                break
            n += len(b)
            if n > cap:
                raise RuntimeError("too big")
            f.write(b)
    return n


def step(name):
    def deco(fn):
        try:
            REP[name] = fn()
        except Exception as e:  # noqa: BLE001
            REP[name] = {"error": repr(e)[:400]}
        print("step", name, "->", str(REP[name])[:200], flush=True)
        return fn
    return deco


def run(cmd, timeout=900):
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    return {"rc": p.returncode, "out": (p.stdout or "")[-300:], "err": (p.stderr or "")[-300:]}


MEN = "https://drive.google.com/drive/folders/17LibivOaUidsQhSkcxP3YYvDr0n7wIwu"
WOMEN = "https://drive.google.com/drive/folders/1c13R--fMqdR6r2MRlcKKsbPky0__T-yJ"
for nm, url in (("men", MEN), ("women", WOMEN)):
    @step("gdrive_" + nm)
    def _(nm=nm, url=url):
        r = run([sys.executable, "-m", "gdown", "--folder", url, "-O", str(A / ("q" + nm))])
        n = len(list((A / ("q" + nm)).rglob("*.fbx")))
        return {"run": r, "fbx": n}


@step("ubc_itch")
def _():
    base = "https://quaternius.itch.io/universal-base-characters"
    op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(CookieJar()))
    page = fetch(base, opener=op).decode("utf-8", "ignore")
    m = re.search(r'name="csrf_token"\s+value="([^"]+)"', page) or re.search(r'csrf_token["\']?\s*[:=]\s*["\']([^"\']+)', page)
    if not m:
        return {"error": "no csrf", "head": page[:200]}
    tok = m.group(1)
    form = {"Content-Type": "application/x-www-form-urlencoded", "Referer": base}
    time.sleep(8)
    j = json.loads(fetch(base + "/download_url", opener=op, data=urllib.parse.urlencode({"csrf_token": tok}).encode(), headers=form).decode())
    time.sleep(8)
    page2 = fetch(j["url"], opener=op, headers={"Referer": base}).decode("utf-8", "ignore")
    ups = re.findall(r'data-upload_id="(\d+)"', page2)
    names = [a or b for a, b in re.findall(r'<strong class="name"[^>]*title="([^"]*)"|<strong class="name"[^>]*>([^<]*)<', page2)]
    out = {"uploads": ups, "names": names[:8], "got": []}
    for i, up in enumerate(ups[:4]):
        nm = names[i] if i < len(names) else f"file{up}.zip"
        if re.search(r"source|blend", nm, re.I) and not re.search(r"standard", nm, re.I):
            out["got"].append((nm, "skipped (paid Source version)"))
            continue
        time.sleep(8)
        r = json.loads(fetch(f"{base}/file/{up}?source=view_game&as_props=1&after_download_lightbox=true", opener=op,
                             data=urllib.parse.urlencode({"csrf_token": tok}).encode(), headers={**form, "Referer": j["url"]}).decode())
        p = A / "ubc" / re.sub(r"[^\w.\-\[\] ]", "_", nm)
        n = download(r["url"], p, cap=300_000_000)
        if p.suffix.lower() == ".zip":
            zipfile.ZipFile(p).extractall(A / "ubc" / p.stem)
            p.unlink()
        out["got"].append((nm, n))
    return out


OGA = "https://opengameart.org"
SFX = ["level-up-power-up-coin-get-13-sounds", "different-steps-on-wood-stone-leaves-gravel-and-mud", "wind1",
       "atmospheric-interaction-sound-pack", "80-cc0-rpg-sfx", "rpg-sound-pack", "54-casino-sound-effects-cards-dice-chips",
       "swishes-sound-pack", "50-rpg-sound-effects", "battle-sound-effects", "loopable-dungeon-ambience"]


@step("sfx")
def _():
    got = {}
    for s in SFX:
        try:
            html = fetch(f"{OGA}/content/{s}").decode("utf-8", "ignore")
            urls = sorted(set(u for u in re.findall(r'https?://opengameart\.org/sites/default/files/[^"\'<>\s]+', html)
                              if u.lower().split("?")[0].endswith((".zip", ".wav", ".ogg"))))
            got[s] = []
            for u in urls[:4]:
                fn = urllib.parse.unquote(u.split("/")[-1].split("?")[0])
                if re.search(r"preview|prev|montage", fn, re.I):
                    continue
                p = A / "sfx" / s / fn
                n = download(u, p, cap=60_000_000)
                if p.suffix.lower() == ".zip":
                    zipfile.ZipFile(p).extractall(A / "sfx" / s / p.stem)
                    p.unlink()
                got[s].append((fn, n // 1024))
        except Exception as e:  # noqa: BLE001
            got[s] = repr(e)[:80]
    return got


@step("vendor_more")
def _():
    manifest, total = [], 0

    def put(src, rel, note):
        nonlocal total
        dst = V / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)
        total += dst.stat().st_size
        manifest.append({"file": str(rel), "kb": dst.stat().st_size // 1024, "license": note})

    for pat, sub in (("qmen/**/*.fbx", "characters/men"), ("qwomen/**/*.fbx", "characters/women"),
                     ("ubc/**/*.glb", "characters/ubc"), ("ubc/**/*.fbx", "characters/ubc")):
        for p in sorted(A.glob(pat)):
            if p.stat().st_size < 30_000_000 and not re.search(r"_LOD|lod\d", p.name):
                put(p, f"{sub}/{p.name}", "CC0 Quaternius")
    seen = set()
    for p in sorted(A.glob("sfx/**/*")):
        if (p.suffix.lower() in (".ogg", ".wav") and p.stat().st_size < 4_000_000 and p.name not in seen
                and not re.search(r"preview|montage|prev_|\.sfk", p.name, re.I)):
            seen.add(p.name)
            if total < 120_000_000:
                put(p, "sfx/" + p.relative_to(A / "sfx").parts[0] + "/" + p.name, "CC0 OpenGameArt")
    old = json.loads((V / "MANIFEST.json").read_text()) if (V / "MANIFEST.json").exists() else []
    (V / "MANIFEST.json").write_text(json.dumps(old + manifest, indent=0))
    return {"added": len(manifest), "total_mb": total // 1_000_000}


Path("reports/assets4.json").write_text(json.dumps(REP, indent=1))
print("assets4 done")
