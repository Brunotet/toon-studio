"""Audio mix: narration + timed SFX (one-shots and loops) + music with ducking -> one loudness-normalised track.

timeline JSON:
  {"duration": 41.0,
   "voice": [{"file": "v01.wav", "t": 0.5}, ...],
   "sfx":   [{"file": "wind.wav", "t": 0.0, "until": 12.0, "gain_db": -16},      # until => looped bed
             {"file": "coin.wav", "t": 15.2, "gain_db": -8}],
   "music": {"file": "pastoral.ogg", "gain_db": -22, "duck_db": -9}}
usage: python studio/mix.py timeline.json out.wav
Only numpy + ffmpeg. Everything is resampled to 48 kHz stereo.
"""
import json
import subprocess
import sys
from pathlib import Path

import numpy as np

SR = 48000


def load(path, max_s=None):
    cmd = ["ffmpeg", "-v", "error", "-i", str(path), "-f", "f32le", "-ac", "2", "-ar", str(SR)]
    if max_s:
        cmd += ["-t", str(max_s)]
    raw = subprocess.run(cmd + ["-"], capture_output=True, check=True).stdout
    return np.frombuffer(raw, dtype=np.float32).reshape(-1, 2).copy()


def db(x):
    return 10 ** (x / 20.0)


def fade(a, fin=0.01, fout=0.05):
    n = len(a)
    fi, fo = min(int(fin * SR), n // 2), min(int(fout * SR), n // 2)
    if fi:
        a[:fi] *= np.linspace(0, 1, fi)[:, None]
    if fo:
        a[-fo:] *= np.linspace(1, 0, fo)[:, None]
    return a


def place(track, clip, t, gain_db=0.0):
    i = int(max(t, 0) * SR)
    if i >= len(track):
        return
    c = clip[: len(track) - i] * db(gain_db)
    track[i:i + len(c)] += c


def loop_bed(clip, seconds):
    n = int(seconds * SR)
    if len(clip) < SR // 2:
        return np.zeros((n, 2), np.float32)
    xf = min(int(0.5 * SR), len(clip) // 3)
    out = np.zeros((n, 2), np.float32)
    pos = 0
    first = True
    while pos < n:
        seg = clip.copy()
        if not first:
            seg[:xf] *= np.linspace(0, 1, xf)[:, None]
        seg[-xf:] *= np.linspace(1, 0, xf)[:, None]
        end = min(pos + len(seg), n)
        out[pos:end] += seg[: end - pos]
        pos += len(seg) - xf
        first = False
    return out


def duck_envelope(voice, depth_db, attack=0.05, release=0.5):
    """1.0 where silent, db(depth) while the narrator speaks (smoothed)."""
    win = int(0.02 * SR)
    mono = np.abs(voice).mean(axis=1)
    rms = np.sqrt(np.convolve(mono ** 2, np.ones(win) / win, mode="same"))
    active = (rms > 0.01).astype(np.float32)
    env = np.empty_like(active)
    a, r = np.exp(-1 / (attack * SR)), np.exp(-1 / (release * SR))
    y = 0.0
    for i, x in enumerate(active):  # one-pole attack/release smoothing
        k = a if x > y else r
        y = k * y + (1 - k) * x
        env[i] = y
    return 1.0 - env * (1.0 - db(depth_db))


def mix(tl, out_wav):
    dur = float(tl["duration"])
    n = int((dur + 1.0) * SR)
    voice = np.zeros((n, 2), np.float32)
    for v in tl.get("voice", []):
        place(voice, load(v["file"]), v["t"], v.get("gain_db", 0.0))
    sfx = np.zeros((n, 2), np.float32)
    for s in tl.get("sfx", []):
        try:
            clip = load(s["file"], max_s=s.get("max_s", 30))
        except Exception as e:  # noqa: BLE001
            print("sfx skipped:", s.get("file"), repr(e)[:80])
            continue
        if s.get("until") is not None:
            bed = loop_bed(clip, max(s["until"] - s["t"], 0.1))
            bed = fade(bed, 0.4, 0.8)
            place(sfx, bed, s["t"], s.get("gain_db", -16))
        else:
            place(sfx, fade(clip, 0.004, 0.08), s["t"], s.get("gain_db", -8))
    music = np.zeros((n, 2), np.float32)
    m = tl.get("music")
    if m and m.get("file"):
        try:
            clip = load(m["file"], max_s=600)
            bed = loop_bed(clip, dur + 1.0)
            bed = fade(bed, 1.5, 2.5)
            env = duck_envelope(voice, m.get("duck_db", -9))
            place(music, bed * env[: len(bed), None], 0.0, m.get("gain_db", -22))
        except Exception as e:  # noqa: BLE001
            print("music skipped:", repr(e)[:80])
    sfx_env = duck_envelope(voice, -4.0, 0.05, 0.3)  # keep effects clear of the narration
    full = voice * db(0.0) + sfx * sfx_env[:, None] + music
    peak = float(np.abs(full).max())
    if peak > 0.98:
        full *= 0.98 / peak
    tmp = Path(out_wav).with_suffix(".raw.wav")
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "f32le", "-ar", str(SR), "-ac", "2", "-i", "-", str(tmp)],
                   input=full.astype(np.float32).tobytes(), check=True)
    # broadcast loudness for online video (-14 LUFS integrated, -1.5 dBTP)
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(tmp), "-af", "loudnorm=I=-14:TP=-1.5:LRA=11", "-ar", str(SR), str(out_wav)], check=True)
    tmp.unlink()
    return {"duration_s": round(len(full) / SR, 2), "voice_peak": round(float(np.abs(voice).max()), 3)}


if __name__ == "__main__":
    tl = json.loads(Path(sys.argv[1]).read_text())
    print(mix(tl, sys.argv[2]))
