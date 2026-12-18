"""Script -> shot list.

The shot list (JSON) is the contract between the *brain* and the *renderer*:
  - the brain can be an LLM (n8n + Groq) that emits this JSON directly, or
  - this deterministic planner, which needs no LLM and no network.
The renderer never reads the script, only the shot list, so any planner can drive it.

usage: python studio/plan.py script.txt out.shots.json [--aspect 9:16] [--voice bm_george]
"""
import argparse
import json
import re
import sys
from pathlib import Path

# ---- vocabulary: words in the script -> semantic action tags (resolved to real clips by the renderer)
ACTIONS = [
    (r"\b(ran|run|rushed|fled|dashed|hurried|raced)\b", "run"),
    (r"\b(walked|went|climbed|followed|led|strolled|marched|came|travel)\w*", "walk"),
    (r"\b(waved|waving|beckon\w*|motioned|gestured)\b", "beckon"),
    (r"\b(found|discovered|noticed|spotted|saw)\b", "discover"),
    (r"\b(pinned|put|placed|tucked|fastened)\b", "hand_to_head"),
    (r"\b(took|take|filled|grabbed|picked|collected|gathered)\b", "collect"),
    (r"\b(appeared|suddenly|startled|surprised|gasped)\b", "surprise"),
    (r"\b(realized|realised|understood|noticed that|discovered that|too late)\b", "realize"),
    (r"\b(cried|wept|sobbed|sad|sorrow|lost|mourned)\b", "sad"),
    (r"\b(laughed|laughing|joy|happy|delighted|cheered)\b", "laugh"),
    (r"\b(said|says|spoke|told|asked|replied|shouted|called)\b", "talk"),
    (r"\b(slammed|crashed|banged|knocked)\b", "flinch"),
    (r"\b(looked|gazed|stared|watched|beheld)\b", "look_around"),
    (r"\b(sat|rested|sleep|slept|lay)\b", "sit"),
    (r"\b(fought|struck|hit|attack\w*)\b", "attack"),
    (r"\b(dance\w*|celebrat\w*)\b", "dance"),
]
# nouns / places -> setting tags (HDRI + dressing) and props
SETTINGS = [
    (r"\b(mountain|hill|meadow|pasture|field|valley)\b", "mountain meadow", ["meadow", "mountain", "grass"]),
    (r"\b(forest|wood|woods|trees)\b", "forest", ["forest", "trees"]),
    (r"\b(hall|cave|cavern|treasure|vault|dungeon|palace)\b", "treasure hall", ["interior", "hall", "cave"]),
    (r"\b(castle|king|queen|throne)\b", "castle", ["castle", "interior"]),
    (r"\b(village|town|street|market)\b", "village", ["village", "street"]),
    (r"\b(river|lake|sea|ocean|shore|beach)\b", "water", ["lake", "river", "beach"]),
    (r"\b(night|dark|moon|midnight)\b", "night", ["night"]),
    (r"\b(house|home|cottage|room|kitchen)\b", "house interior", ["interior", "room"]),
]
PROPS = [
    (r"\b(flock|sheep|lambs?)\b", "sheep"), (r"\b(flower|blossom)\b", "flower"),
    (r"\b(gold|coins?|treasure|jewel\w*|precious stones?|gems?|diamonds?)\b", "treasure"),
    (r"\b(door|gate)\b", "door"), (r"\b(hat|cap)\b", "hat"), (r"\b(tree|trees)\b", "tree"),
    (r"\b(sword|blade)\b", "sword"), (r"\b(fire|flame|torch)\b", "fire"),
]
SFX = [
    (r"\b(mountain|meadow|hill|field|pasture)\b", ("wind", 0.0, True)),
    (r"\b(flock|sheep|lambs?)\b", ("sheep bells", 0.0, True)),
    (r"\b(flower|blossom)\b", ("magic sparkle", 0.3, False)),
    (r"\b(appeared|suddenly)\b", ("magic whoosh", 0.0, False)),
    (r"\b(gold|coins?|treasure|jewel\w*|stones)\b", ("coins", 0.2, False)),
    (r"\b(ran|run|rushed|fled|dashed)\b", ("footsteps run", 0.0, True)),
    (r"\b(walked|went|climbed|followed|led)\b", ("footsteps", 0.0, True)),
    (r"\b(slammed|crashed|banged)\b", ("door slam", 0.4, False)),
    (r"\b(door|gate)\b", ("door creak", 0.0, False)),
    (r"\b(cried|wept|sad)\b", ("sad ambience", 0.0, True)),
    (r"\b(night|dark)\b", ("night ambience", 0.0, True)),
    (r"\b(fire|flame|torch)\b", ("fire crackle", 0.0, True)),
    (r"\b(realized|realised|too late)\b", ("tension sting", 0.0, False)),
]
EMOTION = [
    (r"\b(beautiful|wonderful|joy|happy|delight\w*|love\w*)\b", "wonder"),
    (r"\b(suddenly|appeared|slammed|ran|rushed)\b", "tense"),
    (r"\b(poor|sad|lost|cried|dark|alone|too late|realized|realised)\b", "sorrow"),
    (r"\b(gold|precious|treasure|full of)\b", "awe"),
]
CAMERAS = {
    "calm": ("push_in", "wide", "medium"), "wonder": ("orbit", "medium", "close"),
    "tense": ("handheld_follow", "medium", "medium"), "sorrow": ("pull_out", "close", "wide"),
    "awe": ("crane_up", "medium", "wide"), "neutral": ("push_in", "wide", "medium"),
}


def split_sentences(text):
    text = re.sub(r"\s+", " ", text.strip())
    parts = re.split(r"(?<=[.!?])\s+(?=[A-Z\"'])", text)
    return [p.strip() for p in parts if p.strip()]


def first_match(table, s, idx=1):
    hits = []
    for row in table:
        m = re.search(row[0], s, re.I)
        if m:
            hits.append((m.start(), row))
    hits.sort(key=lambda x: x[0])
    return [h[1] for h in hits]


def plan(text, aspect="9:16", voice="bm_george"):
    sentences = split_sentences(text)
    beats, setting_now = [], None
    for i, s in enumerate(sentences):
        # quoted speech belongs to a second character (the one who speaks)
        quote = re.findall(r'["\u201c](.+?)["\u201d]', s)
        acts = [a[1] for a in first_match(ACTIONS, s)] or ["idle_talk" if quote else "idle"]
        st = first_match(SETTINGS, s)
        if st:
            setting_now = (st[0][1], st[0][2])
        elif setting_now is None:
            setting_now = ("neutral outdoors", ["outdoors"])
        emo = "neutral"
        em = first_match(EMOTION, s)
        if em:
            emo = em[0][1]
        cam = CAMERAS.get(emo, CAMERAS["neutral"])
        sfx = []
        for pat, (tag, at, loop) in SFX:
            if re.search(pat, s, re.I) and tag not in [x["tag"] for x in sfx]:
                sfx.append({"tag": tag, "at": at, "loop": loop, "gain_db": -14 if loop else -8})
        props = []
        for pat, name in PROPS:
            if re.search(pat, s, re.I) and name not in props:
                props.append(name)
        beats.append({
            "id": f"b{i + 1:02d}", "text": s, "emotion": emo,
            "setting": {"name": setting_now[0], "hdri_tags": setting_now[1]},
            "actions": acts[:3], "props": props, "sfx": sfx, "has_dialogue": bool(quote),
            "camera": {"move": cam[0], "from": cam[1], "to": cam[2]},
        })
    return {
        "title": (sentences[0][:48] if sentences else "untitled"),
        "aspect": aspect,
        "voice": {"engine": "kokoro", "voice": voice, "speed": 0.95},
        "music": {"mood": "pastoral" if any("meadow" in b["setting"]["name"] for b in beats) else "cinematic", "gain_db": -22},
        "beats": beats,
    }


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("script")
    ap.add_argument("out")
    ap.add_argument("--aspect", default="9:16")
    ap.add_argument("--voice", default="bm_george")
    a = ap.parse_args()
    shots = plan(Path(a.script).read_text(), a.aspect, a.voice)
    Path(a.out).write_text(json.dumps(shots, indent=1))
    print(f"{len(shots['beats'])} beats -> {a.out}")
