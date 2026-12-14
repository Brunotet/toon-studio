"""CPU text-to-speech probe: can free open models narrate on a plain GitHub runner?

Kokoro-82M (Apache-2.0) and, if time allows, Qwen3-TTS 0.6B (Apache-2.0). Writes WAVs + timing
to reports/tts/. We cannot judge voice quality by ear here; the WAVs are for the owner to hear.
"""
import json
import sys
import time
import traceback
from pathlib import Path

out = Path("reports/tts")
out.mkdir(parents=True, exist_ok=True)
rep = {}
LINE = ("A poor shepherd went up the mountain with his flock. There he found a beautiful blue flower "
        "and pinned it to his hat.")

try:
    import numpy as np
    import soundfile as sf
    from kokoro import KPipeline

    t0 = time.time()
    pipe = KPipeline(lang_code="a")  # American English
    rep["kokoro_load_s"] = round(time.time() - t0, 1)
    for voice in ("af_heart", "am_michael", "bm_george", "bf_emma"):
        try:
            t0 = time.time()
            chunks = [a for _, _, a in pipe(LINE, voice=voice, speed=0.95)]
            audio = np.concatenate([np.asarray(c) for c in chunks])
            sf.write(out / f"kokoro_{voice}.wav", audio, 24000)
            rep[f"kokoro_{voice}"] = {"seconds_audio": round(len(audio) / 24000, 2), "gen_s": round(time.time() - t0, 1),
                                      "peak": round(float(np.abs(audio).max()), 3)}
        except Exception as e:  # noqa: BLE001
            rep[f"kokoro_{voice}"] = {"error": repr(e)[:200]}
except Exception as e:  # noqa: BLE001
    rep["kokoro"] = {"error": repr(e)[:300], "trace": traceback.format_exc()[-500:]}

(out / "report.json").write_text(json.dumps(rep, indent=1))
print(json.dumps(rep, indent=1))
