"""Second asset pass: free characters (itch.io free-download flow, MakeHuman CC0 on GitHub),
CC0 sound-effect + music packs from OpenGameArt, and the CMU motion index text.

No API keys, no logins, no purchases. Every step isolated. Writes reports/assets2.json.
usage: python studio/assets2.py [assets-dir]
"""
import http.cookiejar
import json
import os
import re
import shutil
import sys
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path

A = Path(sys.argv[1] if len(sys.argv) > 1 else "assets")
Path("reports").mkdir(exist_ok=True)
UA = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64; rv:120.0) Gecko/20100101 Firefox/120.0", "Accept": "*/*"}
REP = {}
TOKEN = os.environ.get("GITHUB_TOKEN")


def http(url, limit=None, headers=None, timeout=90, opener=None, data=None):
    h = dict(UA)
    h.update(headers or {})
    req = urllib.request.Request(url, headers=h, data=data)
    op = opener.open if opener else urllib.request.urlopen
    with op(req, timeout=timeout) as r:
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
            REP[name] = {"error": repr(e)[:300]}
        print("step", name, "->", str(REP[name])[:200], flush=True)
        return fn
    return deco


def listing(d, cap=40):
    out = [f"{p.relative_to(d)} ({p.stat().st_size // 1024}KB)" for p in sorted(Path(d).rglob("*")) if p.is_file()]
    return {"files": len(out), "sample": out[:cap]}


# ---- itch.io free download flow (what the website does for a $0 / name-your-price project)
def itch_fetch(project_url, dest, want=("zip",)):
    cj = http.cookiejar.CookieJar()
    op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cj))
    page = http(project_url, opener=op).decode("utf-8", "ignore")
    m = re.search(r'name="csrf_token"\s+value="([^"]+)"', page) or re.search(r'csrf_token["\']?\s*[:=]\s*["\']([^"\']+)', page)
    if not m:
        return {"error": "no csrf token", "page_head": page[:200]}
    tok = m.group(1)
    body = urllib.parse.urlencode({"csrf_token": tok}).encode()
    j = json.loads(http(project_url.rstrip("/") + "/download_url", opener=op, data=body,
                        headers={"Content-Type": "application/x-www-form-urlencoded", "Referer": project_url}).decode())
    dl_page = http(j["url"], opener=op, headers={"Referer": project_url}).decode("utf-8", "ignore")
    uploads = re.findall(r'data-upload_id="(\d+)"', dl_page)
    names = re.findall(r'<strong class="name"[^>]*title="([^"]*)"|<strong class="name"[^>]*>([^<]*)<', dl_page)
    names = [a or b for a, b in names]
    out = {"download_page": j["url"], "uploads": uploads, "names": names[:10], "got": []}
    base = project_url.rstrip("/")
    for i, up in enumerate(uploads[:3]):
        body = urllib.parse.urlencode({"csrf_token": tok}).encode()
        r = json.loads(http(f"{base}/file/{up}?source=view_game&as_props=1&after_download_lightbox=true", opener=op, data=body,
                            headers={"Content-Type": "application/x-www-form-urlencoded", "Referer": j["url"]}).decode())
        nm = (names[i] if i < len(names) else f"file{up}.zip")
        p = Path(dest) / re.sub(r"[^\w.\-\[\] ]", "_", nm)
        n = download(r["url"], p, cap=500_000_000)
        if p.suffix.lower() == ".zip":
            zipfile.ZipFile(p).extractall(Path(dest) / p.stem)
        out["got"].append((nm, n))
    return out


@step("ubc_itch_manual")
def _():
    r = itch_fetch("https://quaternius.itch.io/universal-base-characters", A / "ubc")
    return {**r, **listing(A / "ubc")}


# ---- MakeHuman CC0 characters (Mixamo-compatible rig) hosted on GitHub
@step("heaven3d_tree")
def _():
    hdr = {"Authorization": "Bearer " + TOKEN} if TOKEN else {}
    repo = json.loads(http("https://api.github.com/repos/lolgg313/Heaven3D", headers=hdr))
    br = repo["default_branch"]
    tree = json.loads(http(f"https://api.github.com/repos/lolgg313/Heaven3D/git/trees/{br}?recursive=1", headers=hdr, limit=30_000_000))
    items = [(t["path"], t.get("size", 0)) for t in tree["tree"] if t["type"] == "blob"]
    models = [(p, s) for p, s in items if re.search(r"\.(glb|gltf|fbx|vrm)$", p, re.I)]
    mh = [(p, s) for p, s in items if "mh_" in p.lower() or "makehuman" in p.lower()]
    lic = [p for p, _ in items if re.search(r"licen[sc]e|credits|readme", p, re.I)][:12]
    return {"branch": br, "license": (repo.get("license") or {}).get("spdx_id"), "files": len(items),
            "models": models[:60], "n_models": len(models), "mh_paths": mh[:40], "license_files": lic}


# ---- OpenGameArt CC0 sound packs + music
OGA = "https://opengameart.org"
AUDIO = (".zip", ".wav", ".ogg", ".mp3", ".flac")


def oga_pack(slug, dest, per_file_cap=90_000_000):
    html = http(f"{OGA}/content/{slug}").decode("utf-8", "ignore")
    urls = sorted(set(u for u in re.findall(r'https?://opengameart\.org/sites/default/files/[^"\'<>\s]+', html)
                      if u.lower().split("?")[0].endswith(AUDIO)))
    got = []
    for u in urls[:6]:
        fn = urllib.parse.unquote(u.split("/")[-1].split("?")[0])
        p = dest / slug / fn
        try:
            n = download(u, p, cap=per_file_cap)
            if p.suffix.lower() == ".zip":
                zipfile.ZipFile(p).extractall(dest / slug / p.stem)
                p.unlink()
            got.append((fn, n))
        except Exception as e:  # noqa: BLE001
            got.append((fn, repr(e)[:60]))
    return got


SFX_SLUGS = ["level-up-power-up-coin-get-13-sounds", "different-steps-on-wood-stone-leaves-gravel-and-mud", "wind1",
             "atmospheric-interaction-sound-pack", "80-cc0-rpg-sfx", "rpg-sound-pack", "54-casino-sound-effects-cards-dice-chips",
             "swishes-sound-pack", "50-rpg-sound-effects", "battle-sound-effects", "loopable-dungeon-ambience"]


@step("oga_sfx")
def _():
    out = {}
    for s in SFX_SLUGS:
        try:
            out[s] = oga_pack(s, A / "sfx")
        except Exception as e:  # noqa: BLE001
            out[s] = repr(e)[:100]
    return {"packs": out, **listing(A / "sfx", 25)}


@step("oga_music")
def _():
    page = http(OGA + "/art-search-advanced?keys=&field_art_type_tid%5B%5D=12&field_art_licenses_tid%5B%5D=4&sort_by=count&sort_order=DESC").decode("utf-8", "ignore")
    slugs = []
    for s in re.findall(r"/content/([a-z0-9\-]+)", page):
        if s not in slugs and s not in ("faq", "irc-web-chat-rules"):
            slugs.append(s)
    out = {}
    for s in slugs[:14]:
        try:
            out[s] = oga_pack(s, A / "music", per_file_cap=60_000_000)
        except Exception as e:  # noqa: BLE001
            out[s] = repr(e)[:100]
    return {"slugs": slugs[:14], "packs": out, **listing(A / "music", 25)}


# ---- CMU description index (text file in the same repo)
@step("cmu_index_text")
def _():
    t = http("https://raw.githubusercontent.com/una-dinosauria/cmu-mocap/master/cmu-mocap-index-text.txt", limit=2_000_000).decode("utf-8", "ignore")
    (A / "cmu_index.txt").write_text(t)
    lines = [l for l in t.splitlines() if l.strip()]
    return {"lines": len(lines), "head": lines[:30]}


Path("reports/assets2.json").write_text(json.dumps(REP, indent=1))
print("assets2 report written")
