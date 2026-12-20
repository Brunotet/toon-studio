"""Narration: shot list -> per-beat WAV files + exact timings.

Engines (all free, run on a plain CPU):
  kokoro  Kokoro-82M, Apache-2.0 (default; faster than real time on a GitHub runner)
  sine    placeholder tones, for tests with no model download
Quoted speech ("...") is spoken by a second voice, so dialogue sounds like a different person.
Pace follows the beat's emotion (tense = quicker, sorrow/awe = slower).

usage: python studio/tts.py shots.json out_dir [--engine kokoro]
writes out_dir/timing.json:  [{"id","file","start","end","segments":[{"text","voice","start","end"}]}]
"""
import argparse
import json
import re
from pathlib import Path

import numpy as np

SR = 24000
PACE = {"tense": 1.06, "wonder": 0.97, "awe": 0.9, "sorrow": 0.88, "neutral": 0.96}
GAP_BEAT = 0.45      # silence between beats (s)
GAP_SEG = 0.18       # silence between narration and quoted speech
DIALOGUE_VOICE = {"bm_george": "am_michael", "am_michael": "bm_george", "af_heart": "am_michael", "bf_emma": "bm_george"}


def split_speech(text):
    """[(is_quote, text)] keeping order; handles straight and curly quotes."""
    out, pos = [], 0
    for m in re.finditer(r'["\u201c](.+?)["\u201d]', text):
        if m.start() > pos and text[pos:m.start()].strip(" ,"):
            out.append((False, text[pos:m.start()].strip()))
        out.append((True, m.group(1).strip()))
        pos = m.end()
    if text[pos:].strip(" ,"):
        out.append((False, text[pos:].strip()))
    return out or [(False, text)]


class Kokoro:
    def __init__(self):
        from kokoro import KPipeline
        self.pipes = {}
        self.KPipeline = KPipeline

    def say(self, text, voice, speed):
        # American pipeline first: verified on a plain runner for all four voices; British G2P only as a bonus
        for lang in ["a"]:
            try:
                if lang not in self.pipes:
                    self.pipes[lang] = self.KPipeline(lang_code=lang)
                chunks = [np.asarray(a) for _, _, a in self.pipes[lang](text, voice=voice, speed=speed)]
                if chunks:
                    return np.concatenate(chunks)
            except Exception as e:  # noqa: BLE001
                print("kokoro lang", lang, "failed:", repr(e)[:300], flush=True)
        raise RuntimeError("kokoro failed for voice " + voice)


class Sine:
    def say(self, text, voice, speed):
        n = max(int(len(text.split()) * 0.33 * SR / speed), SR // 2)
        t = np.arange(n) / SR
        return (0.2 * np.sin(2 * np.pi * (180 + 40 * (hash(voice) % 5)) * t) * (np.sin(2 * np.pi * 3 * t) > -0.3)).astype(np.float32)


def write_wav(path, audio):
    import wave
    w = wave.open(str(path), "wb")
    w.setnchannels(1)
    w.setsampwidth(2)
    w.setframerate(SR)
    w.writeframes((np.clip(audio, -1, 1) * 32767).astype("<i2").tobytes())
    w.close()


def run(shots, out_dir, engine="kokoro"):
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    eng = Kokoro() if engine == "kokoro" else Sine()
    narrator = shots["voice"]["voice"]
    speaker = shots["voice"].get("dialogue_voice") or DIALOGUE_VOICE.get(narrator, "am_michael")
    base = float(shots["voice"].get("speed", 0.95))
    t, timing = 0.0, []
    for b in shots["beats"]:
        speed = base * PACE.get(b.get("emotion", "neutral"), 0.96) / 0.96
        parts, segs, cur = [], [], 0.0
        for is_q, txt in split_speech(b["text"]):
            voice = speaker if is_q else narrator
            a = eng.say(txt, voice, speed)
            if parts:
                parts.append(np.zeros(int(GAP_SEG * SR), np.float32))
                cur += GAP_SEG
            segs.append({"text": txt, "voice": voice, "start": round(t + cur, 3), "end": round(t + cur + len(a) / SR, 3)})
            parts.append(a)
            cur += len(a) / SR
        audio = np.concatenate(parts)
        f = out / f"{b['id']}.wav"
        write_wav(f, audio)
        timing.append({"id": b["id"], "file": str(f), "start": round(t, 3), "end": round(t + len(audio) / SR, 3), "segments": segs})
        t += len(audio) / SR + GAP_BEAT
    (out / "timing.json").write_text(json.dumps(timing, indent=1))
    return timing


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("shots")
    ap.add_argument("out")
    ap.add_argument("--engine", default="kokoro")
    a = ap.parse_args()
    tm = run(json.loads(Path(a.shots).read_text()), a.out, a.engine)
    print(f"{len(tm)} beats, total {tm[-1]['end']:.1f}s")
