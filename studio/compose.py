"""Finishing: pick sound effects + music from the vendored CC0 libraries, mix with the narration, mux with the frames.

usage: python3 studio/compose.py shots.json timing.json frames_dir out.mp4 [--vendor vendor] [--fps 12]
SFX are never generated: every sound is a real recording from vendor/sfx (or vendor/music for score);
a missing sound is skipped and listed in compose_log.json.
"""
import argparse
import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mix as MIX  # noqa: E402
from plan import SFX as SFX_TABLE  # noqa: E402

KEYWORDS = {
    "wind": ["wind", "breeze", "air", "ambience", "ambient"], "sheep bells": ["bell", "chime", "ring", "animal"],
    "magic sparkle": ["magic", "sparkle", "spell", "chime", "power", "pickup", "coin", "star"],
    "magic whoosh": ["whoosh", "swish", "magic", "spell", "swoosh", "teleport"],
    "coins": ["coin", "gold", "chip", "money", "pick", "cash", "treasure"],
    "footsteps": ["step", "foot", "walk", "grass", "leaves", "gravel"], "footsteps run": ["step", "run", "foot", "gravel", "leaves"],
    "door slam": ["door", "slam", "close", "shut", "bang", "thud", "impact"], "door creak": ["door", "creak", "open", "wood"],
    "tension sting": ["sting", "impact", "hit", "boom", "drone", "dark", "tension"], "fire crackle": ["fire", "crackle", "flame", "torch"],
    "night ambience": ["night", "ambien", "cave", "drone", "dungeon"], "sad ambience": ["ambien", "drone", "sad", "dark", "cave"],
}
MOODS = {
    "pastoral": ["pastor", "spring", "field", "meadow", "folk", "shire", "village", "nature", "bard", "inn", "gentle", "piano", "next"],
    "cinematic": ["epic", "orchestr", "mystery", "lament", "cinematic", "fantasy", "theme", "ambien", "piano", "dark"],
}


def index(folder, exts):
    return [p for p in sorted(Path(folder).glob("**/*")) if p.suffix.lower() in exts] if Path(folder).exists() else []


def choose(files, words, key):
    scored = []
    for p in files:
        low = str(p).lower()
        sc = sum(low.count(w) for w in words)
        if sc:
            scored.append((sc, p))
    if not scored:
        return None
    top = max(s for s, _ in scored)
    best = sorted([p for s, p in scored if s >= top - 0 and True], key=lambda p: hashlib.md5((str(p) + key).encode()).hexdigest())
    return best[0]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("shots")
    ap.add_argument("timing")
    ap.add_argument("frames")
    ap.add_argument("out")
    ap.add_argument("--vendor", default="vendor")
    ap.add_argument("--fps", type=int, default=12)
    a = ap.parse_args()
    shots = json.loads(Path(a.shots).read_text())
    timing = json.loads(Path(a.timing).read_text())
    tmap = {t["id"]: t for t in timing}
    V = Path(a.vendor)
    sfx_files = index(V / "sfx", {".ogg", ".wav", ".flac"})
    music_files = index(V / "music", {".ogg", ".mp3", ".wav", ".flac"})
    log = {"sfx": [], "missing": [], "music": None}
    total = timing[-1]["end"] + 1.8
    tl = {"duration": total, "voice": [], "sfx": [], "music": None}
    for t in timing:
        tl["voice"].append({"file": t["file"], "t": t["start"]})

    beds = {}  # tag -> [start, end, gain]
    for bi, b in enumerate(shots["beats"]):
        t0 = tmap[b["id"]]["start"]
        t1 = tmap[shots["beats"][bi + 1]["id"]]["start"] if bi + 1 < len(shots["beats"]) else total
        vdur = tmap[b["id"]]["end"] - t0
        for s in b.get("sfx", []):
            tag = s["tag"]
            if s.get("loop"):
                if tag in beds and abs(beds[tag][1] - t0) < 0.6:
                    beds[tag][1] = t1
                else:
                    if tag in beds:
                        tl["sfx"].append({"tag": tag, "file": beds[tag][3], "t": beds[tag][0], "until": beds[tag][1], "gain_db": beds[tag][2]})
                    f = choose(sfx_files, KEYWORDS.get(tag, tag.split()), tag + b["id"])
                    if f:
                        beds[tag] = [t0, t1, s.get("gain_db", -16), str(f)]
                    else:
                        log["missing"].append(tag)
            else:
                f = choose(sfx_files, KEYWORDS.get(tag, tag.split()), tag + b["id"])
                if not f:
                    log["missing"].append(tag)
                    continue
                frac = 0.0
                for pat, (tg, at, loop) in SFX_TABLE:
                    if tg == tag:
                        m = re.search(pat, b["text"], re.I)
                        if m:
                            frac = m.start() / max(len(b["text"]), 1)
                tl["sfx"].append({"tag": tag, "file": str(f), "t": t0 + frac * vdur + 0.1, "gain_db": s.get("gain_db", -8), "max_s": 6})
    for tag, (st, en, g, f) in beds.items():
        tl["sfx"].append({"tag": tag, "file": f, "t": st, "until": en, "gain_db": g})
    for s in tl["sfx"]:
        log["sfx"].append({k: s[k] for k in ("tag", "file", "t") if k in s})
    mood = shots.get("music", {}).get("mood", "cinematic")
    mf = choose(music_files, MOODS.get(mood, MOODS["cinematic"]), mood) or (music_files[0] if music_files else None)
    if mf:
        tl["music"] = {"file": str(mf), "gain_db": shots.get("music", {}).get("gain_db", -22) + 2, "duck_db": -9}
        log["music"] = str(mf)
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    (out.parent / "timeline.json").write_text(json.dumps(tl, indent=1))
    wav = out.with_suffix(".wav")
    log["mix"] = MIX.mix(tl, str(wav))
    vf = "fps=24,eq=contrast=1.06:saturation=1.12,vignette=PI/6,noise=alls=3:allf=t"
    cmd = ["ffmpeg", "-y", "-v", "error", "-framerate", str(a.fps), "-pattern_type", "glob", "-i", str(Path(a.frames) / "f_*.png"),
           "-i", str(wav), "-vf", vf, "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "17", "-preset", "medium",
           "-c:a", "aac", "-b:a", "192k", "-shortest", str(out)]
    log["ffmpeg"] = subprocess.run(cmd, capture_output=True, text=True).stderr[-400:]
    (out.parent / "compose_log.json").write_text(json.dumps(log, indent=1))
    print("composed", out, "| sfx", len(tl["sfx"]), "| missing", sorted(set(log["missing"])), "| music", log["music"])


if __name__ == "__main__":
    main()
