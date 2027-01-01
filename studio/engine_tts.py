import json, math
import numpy as np
import soundfile as sf
from kokoro import KPipeline

SR = 24000
FPS = 24
spec = json.load(open('shots/engine_spec.json'))
voices = {c['id']: c.get('voice', 'am_michael') for c in spec['characters']}
voices['narrator'] = 'bm_george'
pipes = {}

def say(text, voice):
    code = voice[0]
    if code not in pipes:
        pipes[code] = KPipeline(lang_code=code)
    parts = [np.asarray(audio, dtype=np.float32) for _, _, audio in pipes[code](text, voice=voice, speed=0.95)]
    return np.concatenate(parts)

track, mouth, beats = [], [], []
start = 1
hop = SR // FPS
for b in spec['beats']:
    line = b.get('line', '').strip()
    audio = say(line, voices.get(b.get('speaker'), 'bm_george')) if line else np.zeros(1, dtype=np.float32)
    frames = int(math.ceil(max(2.6, len(audio) / SR + 0.45) * FPS))
    buf = np.zeros(frames * hop, dtype=np.float32)
    lead = int(0.15 * SR)
    n = min(len(audio), len(buf) - lead)
    buf[lead:lead + n] = audio[:n]
    track.append(buf)
    peak = max(1e-4, float(np.abs(audio).max()))
    for i in range(frames):
        seg = buf[i * hop:(i + 1) * hop]
        mouth.append(round(min(1.0, float(np.sqrt(np.mean(seg ** 2))) / peak * 4.0), 3))
    beats.append({'start': start, 'frames': frames})
    start += frames
    print('PROBE VOICE', b.get('speaker'), round(len(audio) / SR, 2), 's')
sf.write('out/engine/narration.wav', np.concatenate(track), SR)
json.dump({'beats': beats, 'total': start - 1, 'mouth': mouth}, open('out/engine/timing.json', 'w'))
print('PROBE VOICE total frames', start - 1)
