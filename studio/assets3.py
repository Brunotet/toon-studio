"""Asset pass 3: itch.io free download (fixed), cinematic CC0 music by keyword, then vendor everything CC0.

usage: python studio/assets3.py [assets-dir] [vendor-dir]
"""
import json
import re
import shutil
import sys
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


def fetch(url, limit=None, headers=None, timeout=90, opener=None, data=None):
    h = dict(UA)
    h.update(headers or {})
    op = opener.open if opener else urllib.request.urlopen
    with op(urllib.request.Request(url, headers=h, data=data), timeout=timeout) as r:
        return r.read(limit) if limit else r.read()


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


@step("ubc_itch")
def _():
    base = "https://quaternius.itch.io/universal-base-characters"
    op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(CookieJar()))
    page = fetch(base, opener=op).decode("utf-8", "ignore")
    m = re.search(r'name="csrf_token"\s+value="([^"]+)"', page) or re.search(r'csrf_token["\']?\s*[:=]\s*["\']([^"\']+)', page)
    if not m:
        return {"error": "no csrf", "head": page[:300]}
    tok = m.group(1)
    form = {"Content-Type": "application/x-www-form-urlencoded", "Referer": base}
    j = json.loads(fetch(base + "/download_url", opener=op, data=urllib.parse.urlencode({"csrf_token": tok}).encode(), headers=form).decode())
    page2 = fetch(j["url"], opener=op, headers={"Referer": base}).decode("utf-8", "ignore")
    ups = re.findall(r'data-upload_id="(\d+)"', page2)
    names = [a or b for a, b in re.findall(r'<strong class="name"[^>]*title="([^"]*)"|<strong class="name"[^>]*>([^<]*)<', page2)]
    out = {"uploads": ups, "names": names[:8], "got": []}
    for i, up in enumerate(ups[:4]):
        nm = names[i] if i < len(names) else f"file{up}.zip"
        if re.search(r"source|blend", nm, re.I) and not re.search(r"standard", nm, re.I):
            out["got"].append((nm, "skipped (not the free Standard)"))
            continue
        r = json.loads(fetch(f"{base}/file/{up}?source=view_game&as_props=1&after_download_lightbox=true", opener=op,
                             data=urllib.parse.urlencode({"csrf_token": tok}).encode(), headers={**form, "Referer": j["url"]}).decode())
        p = A / "ubc" / re.sub(r"[^\w.\-\[\] ]", "_", nm)
        n = download(r["url"], p, cap=300_000_000)
        if p.suffix.lower() == ".zip":
            zipfile.ZipFile(p).extractall(A / "ubc" / p.stem)
            p.unlink()
        out["got"].append((nm, n))
    return out


MUSIC_KEYS = ["orchestral", "cinematic", "fantasy", "ambient", "piano", "emotional", "epic", "pastoral", "medieval", "mystery"]


@step("oga_music_keywords")
def _():
    out = {}
    for k in MUSIC_KEYS:
        try:
            html = fetch("https://opengameart.org/art-search-advanced?keys=" + k + "&field_art_type_tid%5B%5D=12&field_art_licenses_tid%5B%5D=4&sort_by=count&sort_order=DESC").decode("utf-8", "ignore")
            slugs = []
            for s in re.findall(r"/content/([a-z0-9\-]+)", html):
                if s not in slugs and s not in ("faq",) and not s.startswith("irc"):
                    slugs.append(s)
            out[k] = slugs[:4]
        except Exception as e:  # noqa: BLE001
            out[k] = repr(e)[:80]
    got = {}
    for k, slugs in out.items():
        if isinstance(slugs, str):
            continue
        for s in slugs:
            if s in got:
                continue
            try:
                page = fetch(f"https://opengameart.org/content/{s}").decode("utf-8", "ignore")
                urls = sorted(set(u for u in re.findall(r'https?://opengameart\.org/sites/default/files/[^"\'<>\s]+', page)
                                  if u.lower().split("?")[0].endswith((".ogg", ".mp3", ".wav", ".flac"))))
                urls = [u for u in urls if not u.lower().split("?")[0].endswith(".mp3.ogg") and "preview" not in u.lower()]
                got[s] = []
                for u in urls[:3]:
                    fn = urllib.parse.unquote(u.split("/")[-1].split("?")[0])
                    n = download(u, A / "music2" / k / s / fn, cap=40_000_000)
                    got[s].append((k, fn, n // 1024))
            except Exception as e:  # noqa: BLE001
                got[s] = repr(e)[:80]
    return {"queries": out, "downloaded": got}


# ---- vendor everything CC0 we need into the repo (so later runs and tests are instant)
@step("vendor")
def _():
    V.mkdir(parents=True, exist_ok=True)
    manifest, total = [], 0

    def put(src, rel, note):
        nonlocal total
        dst = V / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)
        total += dst.stat().st_size
        manifest.append({"file": str(rel), "kb": dst.stat().st_size // 1024, "license": note})

    for p in A.glob("ual1/**/*.glb"):
        put(p, "animations/ual1/" + p.name, "CC0 Quaternius Universal Animation Library (Standard)")
    for p in A.glob("ual2/**/*.glb"):
        put(p, "animations/ual2/" + p.name, "CC0 Quaternius Universal Animation Library 2 (Standard)")
    for pat, sub in (("qmen/**/*.fbx", "characters/men"), ("qwomen/**/*.fbx", "characters/women"), ("ubc/**/*.glb", "characters/ubc"), ("ubc/**/*.fbx", "characters/ubc")):
        for p in A.glob(pat):
            if p.stat().st_size < 30_000_000:
                put(p, f"{sub}/{p.name}", "CC0 Quaternius")
    seen = set()
    for p in sorted(A.glob("sfx/**/*")):
        if p.suffix.lower() in (".ogg", ".wav", ".flac") and p.stat().st_size < 4_000_000 and not re.search(r"preview|montage|prev_", p.name, re.I) and p.name not in seen:
            seen.add(p.name)
            if total < 140_000_000:
                put(p, "sfx/" + p.parent.relative_to(A / "sfx").parts[0] + "/" + p.name, "CC0 OpenGameArt")
    mseen = set()
    for p in sorted(A.glob("music*/**/*")):
        if p.suffix.lower() in (".ogg", ".mp3", ".flac") and 300_000 < p.stat().st_size < 14_000_000 and not p.name.endswith(".mp3.ogg") and p.stem not in mseen:
            mseen.add(p.stem)
            if total < 260_000_000:
                put(p, "music/" + p.name, "CC0 OpenGameArt")
    (V / "MANIFEST.json").write_text(json.dumps(manifest, indent=0))
    return {"files": len(manifest), "total_mb": total // 1_000_000}


Path("reports/assets3.json").write_text(json.dumps(REP, indent=1))
print("assets3 done")
