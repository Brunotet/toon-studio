"""Fetch every free (CC0 / royalty-free) asset source the studio uses, and report what worked.

Runs on a GitHub runner (full internet). Nothing here needs a login, an API key or a purchase.
Every step is isolated: one failure never stops the others. Writes reports/assets.json.

usage: python studio/assets.py [assets-dir]
"""
import json
import os
import re
import shutil
import subprocess
import sys
import urllib.request
import zipfile
from pathlib import Path

A = Path(sys.argv[1] if len(sys.argv) > 1 else "assets")
A.mkdir(parents=True, exist_ok=True)
Path("reports").mkdir(exist_ok=True)
UA = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) toon-studio", "Accept": "*/*"}
REP = {}
TOKEN = os.environ.get("GITHUB_TOKEN")


def http(url, limit=None, headers=None, timeout=90):
    h = dict(UA)
    h.update(headers or {})
    with urllib.request.urlopen(urllib.request.Request(url, headers=h), timeout=timeout) as r:
        return r.read(limit) if limit else r.read()


def download(url, dest):
    dest.parent.mkdir(parents=True, exist_ok=True)
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=180) as r, open(dest, "wb") as f:
        shutil.copyfileobj(r, f, 1 << 20)
    return dest.stat().st_size


def run(cmd, timeout=900):
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    return {"rc": p.returncode, "out": (p.stdout or "")[-700:], "err": (p.stderr or "")[-700:]}


def step(name):
    def deco(fn):
        try:
            REP[name] = fn()
        except Exception as e:  # noqa: BLE001
            REP[name] = {"error": repr(e)[:300]}
        print("step", name, "->", str(REP[name])[:160], flush=True)
        return fn
    return deco


def listing(d, cap=60):
    out = []
    for p in sorted(Path(d).rglob("*")):
        if p.is_file():
            out.append(f"{p.relative_to(d)} ({p.stat().st_size // 1024}KB)")
    return {"files": len(out), "sample": out[:cap]}


# ---- 1) Quaternius Universal Animation Library 1 + 2 (CC0) from OpenGameArt
@step("ual1")
def _():
    z = A / "ual1.zip"
    n = download("https://opengameart.org/sites/default/files/universal_animation_librarystandard.zip", z)
    zipfile.ZipFile(z).extractall(A / "ual1")
    z.unlink()
    return {"bytes": n, **listing(A / "ual1")}


@step("ual2")
def _():
    z = A / "ual2.zip"
    n = download("https://opengameart.org/sites/default/files/universal_animation_library_2standard.zip", z)
    zipfile.ZipFile(z).extractall(A / "ual2")
    z.unlink()
    return {"bytes": n, **listing(A / "ual2")}


# ---- 2) Quaternius Universal Base Characters (CC0) from itch.io via itch-dl (free, no login)
@step("ubc_itch_dl")
def _():
    r = run(["itch-dl", "--download-to", str(A / "ubc"), "https://quaternius.itch.io/universal-base-characters"], 1200)
    return {"run": r, **listing(A / "ubc")}


# ---- 3) Quaternius Animated Men / Women packs (CC0) from public Google Drive folders
for nm, url in (("men", "https://drive.google.com/drive/folders/17LibivOaUidsQhSkcxP3YYvDr0n7wIwu"),
                ("women", "https://drive.google.com/drive/folders/1c13R--fMqdR6r2MRlcKKsbPky0__T-yJ")):
    @step("gdrive_" + nm)
    def _(nm=nm, url=url):
        r = run(["gdown", "--folder", url, "-O", str(A / ("q" + nm))], 900)
        return {"run": r, **listing(A / ("q" + nm))}


# ---- 4) CMU mocap (free for any use) as BVH on GitHub: index every motion, fetch a few
@step("cmu_tree")
def _():
    hdr = {"Authorization": "Bearer " + TOKEN} if TOKEN else {}
    repo = json.loads(http("https://api.github.com/repos/una-dinosauria/cmu-mocap", headers=hdr))
    br = repo["default_branch"]
    tree = json.loads(http(f"https://api.github.com/repos/una-dinosauria/cmu-mocap/git/trees/{br}?recursive=1", headers=hdr, limit=20_000_000))
    paths = [t["path"] for t in tree["tree"] if t["type"] == "blob"]
    bvh = [p for p in paths if p.lower().endswith(".bvh")]
    other = [p for p in paths if not p.lower().endswith(".bvh")][:40]
    (A / "cmu_index.json").write_text(json.dumps({"branch": br, "bvh": bvh}))
    got = []
    for p in bvh[:3] + bvh[len(bvh) // 2: len(bvh) // 2 + 2]:
        try:
            n = download(f"https://raw.githubusercontent.com/una-dinosauria/cmu-mocap/{br}/{p}", A / "cmu_samples" / Path(p).name)
            got.append((p, n))
        except Exception as e:  # noqa: BLE001
            got.append((p, repr(e)[:80]))
    return {"branch": br, "truncated": tree.get("truncated"), "total_files": len(paths), "bvh_files": len(bvh),
            "bvh_sample": bvh[:8], "other_files": other, "samples": got}


@step("cmu_descriptions")
def _():
    html = http("http://mocap.cs.cmu.edu/search.php?subjectnumber=%25&motion=%25&maincat=%25&subcat=%25&subjectname=%25", limit=3_000_000).decode("utf-8", "ignore")
    rows = re.findall(r"<tr[^>]*>(.*?)</tr>", html, re.S | re.I)
    parsed = []
    for r in rows:
        cells = [re.sub(r"<[^>]+>|\s+", " ", c).strip() for c in re.findall(r"<td[^>]*>(.*?)</td>", r, re.S | re.I)]
        if len(cells) >= 3 and re.match(r"^\d+$", cells[0] or ""):
            parsed.append(cells[:4])
    (A / "cmu_descriptions.json").write_text(json.dumps(parsed))
    return {"html_bytes": len(html), "rows": len(rows), "parsed": len(parsed), "sample": parsed[:6], "head": html[:300]}


# ---- 5) Sonniss GDC game-audio bundles: index only (range requests), extract on demand later
@step("sonniss_index")
def _():
    from remotezip import RemoteZip
    url = "https://downloads.sonniss.com/Sonniss.com%20-%20GDC%20-%20Game%20Audio%20Bundle%201of5.zip"
    with RemoteZip(url) as z:
        infos = z.infolist()
        wavs = [i for i in infos if i.filename.lower().endswith((".wav", ".flac", ".ogg", ".mp3"))]
        small = sorted(wavs, key=lambda i: i.file_size)[200]
        z.extract(small, A / "sonniss_test")
        return {"entries": len(infos), "audio": len(wavs), "sample_names": [i.filename for i in wavs[:8]],
                "extracted": small.filename, "extracted_kb": small.file_size // 1024}


# ---- 6) Poly Haven CC0 HDRIs + models (API)
@step("polyhaven")
def _():
    out = {}
    for t in ("hdris", "models"):
        d = json.loads(http("https://api.polyhaven.com/assets?t=" + t, limit=20_000_000))
        slim = {k: {"name": v.get("name"), "cats": v.get("categories"), "tags": v.get("tags")} for k, v in d.items()}
        (A / f"polyhaven_{t}.json").write_text(json.dumps(slim))
        out[t] = {"count": len(d), "sample": list(slim)[:10]}
    return out


# ---- 7) What did we end up with?
REP["asset_tree"] = {}
for ext in ("glb", "gltf", "fbx", "bvh", "blend", "wav", "ogg", "mp3"):
    files = [str(p) for p in A.rglob("*." + ext)]
    REP["asset_tree"][ext] = {"count": len(files), "sample": files[:6]}
Path("reports/assets.json").write_text(json.dumps(REP, indent=1))
print("assets report written")
