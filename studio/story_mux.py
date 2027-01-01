import json, os, glob, subprocess

spec = json.load(open('shots/story_spec.json'))
timing = json.load(open('out/story/timing.json'))

def ts(s):
    return ('%02d:%02d:%06.3f' % (int(s // 3600), int(s % 3600 // 60), s % 60)).replace('.', ',')

audio = sorted(p for p in glob.glob('vendor/**/*', recursive=True) if p.lower().endswith(('.ogg', '.mp3', '.wav', '.flac')))

def pick(folder, *words):
    pool = [p for p in audio if folder in p.lower()]
    for w in words:
        for p in pool:
            if w in os.path.basename(p).lower():
                return p
    return None

music = pick('vendor/music', 'pastoral', 'bard', 'inn', 'spring') or next((p for p in audio if 'vendor/music' in p), None)
sounds = {'wind': pick('vendor/sfx', 'wind'), 'coin': pick('vendor/sfx', 'coin'), 'door': pick('vendor/sfx', 'door'), 'magic': pick('vendor/sfx', 'magic', 'spell', 'chime', 'swish'), 'step': pick('vendor/sfx', 'footstep', 'step')}
print('PROBE MUSIC', music)
print('PROBE SFX', sounds)
srt, events = [], []
for i, (b, t) in enumerate(zip(spec['beats'], timing['beats'])):
    start = (t['start'] - 1) / 24.0
    length = t['frames'] / 24.0
    srt += [str(i + 1), ts(start) + ' --> ' + ts(start + length - 0.1), b.get('line', ''), '']
    ev = b.get('event')
    if b.get('scene') in ('mountain', 'exit'):
        events.append(('wind', start, length, 0.1))
    if ev == 'man_appears':
        events.append(('magic', start + 0.05, 2.5, 0.6))
    if ev == 'flower_found':
        events.append(('magic', start + length * 0.6, 1.5, 0.3))
    if ev == 'door_slam':
        events.append(('door', start + length * 0.4, 2.5, 1.0))
    if b.get('scene') == 'hall' and b.get('action') in ('bend', 'run', 'look_around'):
        events.append(('coin', start + 0.3, min(2.5, length), 0.4))
    if b.get('action') in ('climb', 'run', 'walk'):
        events.append(('step', start, length, 0.25))
open('out/story/subs.srt', 'w').write(chr(10).join(srt))
inputs = ['-framerate', '12', '-i', 'out/story/frames/f%05d.png', '-i', 'out/story/narration.wav']
filters = ['[1:a]volume=1.5[n]']
labels = ['[n]']
idx = 2
if music:
    inputs += ['-stream_loop', '-1', '-i', music]
    filters.append('[%d:a]volume=0.1[m]' % idx)
    labels.append('[m]')
    idx += 1
for name, at, length, vol in events:
    if not sounds.get(name):
        continue
    inputs += ['-i', sounds[name]]
    ms = int(at * 1000)
    filters.append('[%d:a]atrim=duration=%.2f,adelay=%d|%d,volume=%.2f[s%d]' % (idx, length, ms, ms, vol, idx))
    labels.append('[s%d]' % idx)
    idx += 1
filters.append(''.join(labels) + 'amix=inputs=%d:duration=first:normalize=0[a]' % len(labels))
q = chr(39)
subs = '[0:v]subtitles=out/story/subs.srt:force_style=' + q + 'FontSize=12,Bold=1,Outline=2,Alignment=2,MarginV=34' + q + '[v]'

def run(video):
    cmd = ['ffmpeg', '-y', '-loglevel', 'error'] + inputs + ['-filter_complex', ';'.join([video] + filters), '-map', '[v]', '-map', '[a]', '-r', '24', '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-c:a', 'aac', '-shortest', 'out/story/video.mp4']
    return subprocess.run(cmd).returncode

if run(subs) != 0:
    print('PROBE captions failed, encoding without them')
    print('PROBE plain encode exit', run('[0:v]null[v]'))
subprocess.run(['ffmpeg', '-y', '-loglevel', 'error', '-i', 'out/story/video.mp4', '-vf', 'fps=1/4,scale=180:320,tile=4x3', '-frames:v', '1', 'out/story/preview.jpg'])
print('PROBE MUX done')
