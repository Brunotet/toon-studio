"""Probe the real internet from a GitHub runner: where do the free CC0 assets actually live?

stdlib only. Writes a JSON report; every network call is wrapped so one failure never stops the rest.
"""
import json
import re
import sys
import urllib.parse
import urllib.request

UA = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) toon-studio-probe", "Accept": "*/*"}
OUT = {}


def get(url, method="GET", timeout=40, limit=400000):
    req = urllib.request.Request(url, headers=UA, method=method)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        body = r.read(limit) if method == "GET" else b""
        return r.status, r.geturl(), dict(r.headers), body


def head(url):
    try:
        s, final, h, _ = get(url, "HEAD")
        return {"status": s, "final": final, "bytes": h.get("Content-Length"), "type": h.get("Content-Type")}
    except Exception as e:  # noqa: BLE001
        return {"error": repr(e)[:160]}


def links(url, pat, cap=40):
    try:
        s, final, h, body = get(url)
        html = body.decode("utf-8", "ignore")
        found = sorted(set(re.findall(pat, html, re.I)))
        return {"status": s, "links": found[:cap]}
    except Exception as e:  # noqa: BLE001
        return {"error": repr(e)[:160]}


# 1) guessed + page-derived direct links for the Quaternius packs on OpenGameArt
OUT["oga_guess"] = {u: head(u) for u in [
    "https://opengameart.org/sites/default/files/universal_animation_librarystandard.zip",
    "https://opengameart.org/sites/default/files/universal_animation_library_2standard.zip",
]}
for name, page in [("oga_ual1", "https://opengameart.org/content/universal-animation-library"),
                   ("oga_ual2", "https://opengameart.org/content/universal-animation-library-2")]:
    OUT[name] = links(page, r'https?://[^"\'\s<>]+\.(?:zip|glb|fbx|blend)')

# 2) Quaternius site + itch pages: any download links?
for name, page in [("q_ual1", "https://quaternius.com/packs/universalanimationlibrary.html"),
                   ("q_ual2", "https://quaternius.com/packs/universalanimationlibrary2.html"),
                   ("q_ubc", "https://quaternius.com/packs/universalbasecharacters.html"),
                   ("q_men", "https://quaternius.com/packs/animatedmen.html"),
                   ("q_women", "https://quaternius.com/packs/animatedwomen.html")]:
    OUT[name] = links(page, r'https?://[^"\'\s<>]*(?:drive\.google|dropbox|mega\.nz|itch\.io|\.zip|github\.com|patreon)[^"\'\s<>]*')

# 3) GitHub search: who hosts CC0 characters / animations / sfx as plain files?
queries = [
    "universal animation library quaternius glb",
    "KayKit character animations",
    "KayKit adventurers character pack",
    "quaternius universal base characters",
    "cmu mocap bvh",
    "cc0 sound effects wav collection",
    "mixamo compatible cc0 humanoid animations glb",
    "cc0 music cinematic ambient collection",
]
OUT["github_search"] = {}
for q in queries:
    try:
        s, _, _, body = get("https://api.github.com/search/repositories?q=" + urllib.parse.quote(q) + "&sort=stars&per_page=6")
        items = json.loads(body.decode())["items"]
        OUT["github_search"][q] = [{"repo": i["full_name"], "stars": i["stargazers_count"], "size_kb": i["size"],
                                    "license": (i.get("license") or {}).get("spdx_id"), "desc": (i.get("description") or "")[:100]}
                                   for i in items]
    except Exception as e:  # noqa: BLE001
        OUT["github_search"][q] = repr(e)[:160]

# 4) KayKit org (Kay Lousberg publishes CC0 packs on GitHub)
try:
    s, _, _, body = get("https://api.github.com/orgs/KayKit-Game-Assets/repos?per_page=100")
    OUT["kaykit_org"] = [{"repo": r["full_name"], "size_kb": r["size"], "license": (r.get("license") or {}).get("spdx_id")}
                         for r in json.loads(body.decode())]
except Exception as e:  # noqa: BLE001
    OUT["kaykit_org"] = repr(e)[:160]

# 5) Poly Haven CC0 API (HDRIs / models / textures)
for t in ("hdris", "models", "textures"):
    try:
        s, _, _, body = get("https://api.polyhaven.com/assets?t=" + t)
        d = json.loads(body.decode())
        OUT["polyhaven_" + t] = {"count": len(d), "sample": list(d)[:12]}
    except Exception as e:  # noqa: BLE001
        OUT["polyhaven_" + t] = repr(e)[:160]

# 6) free sound: Sonniss GDC bundles + a Freesound-free source list
OUT["sonniss"] = links("https://sonniss.com/gameaudiogdc/", r'https?://[^"\'\s<>]+\.(?:zip|7z)|https?://[^"\'\s<>]*(?:drive\.google|mega\.nz|dropbox)[^"\'\s<>]*')
OUT["oga_sfx_page"] = links("https://opengameart.org/art-search-advanced?keys=&field_art_type_tid%5B%5D=13&field_art_licenses_tid%5B%5D=4&sort_by=count&sort_order=DESC",
                           r'/content/[a-z0-9\-]+', 30)

# 7) Hugging Face reachable? (needed for CPU TTS weights)
for name, u in [("hf_kokoro", "https://huggingface.co/hexgrad/Kokoro-82M/resolve/main/config.json"),
                ("hf_qwen3tts06", "https://huggingface.co/Qwen/Qwen3-TTS-12Hz-0.6B-CustomVoice/resolve/main/config.json"),
                ("hf_qwen3tts17vd", "https://huggingface.co/Qwen/Qwen3-TTS-12Hz-1.7B-VoiceDesign/resolve/main/config.json")]:
    OUT[name] = head(u)

with open(sys.argv[1], "w") as f:
    json.dump(OUT, f, indent=1)
print("probe done; keys:", list(OUT))
