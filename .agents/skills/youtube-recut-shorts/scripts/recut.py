"""Recut Shorts pipeline: someone else's gameplay Short -> new English narration, fast cut, upload package.

Run every command with the kit's recut venv:
    .venv-recut/Scripts/python -I .claude/skills/youtube-recut-shorts/scripts/recut.py <command> ...

  new <VID-ID> <slug> <youtube-url> [--day YYYY-MM-DD]   folder, download, video.json skeleton, event map
  map <project>                                          4 fps contact sheets + scene cuts + source speech
  vo <project> [--lines A,C]                             Kokoro per line -> assets/vo/vo.wav + words.json
  plan <project>                                         video.json -> build/edl.json (fast cut)
  build <project> [plate|audio|captions|all]             plate, mix and captions from build/edl.json
  compose <project>                                      index.html
  render <project> [--draft]                             lint + render renders/final.mp4 (or draft.mp4)
  qa <project>                                           measured checks + frame sheets, writes VERIFY.md
  make <project> [--draft]                               plan + build + compose + render + qa
  package <project>                                      UPLOAD/<title>.mp4 + <title>.txt, DAFTAR.md
  status <project> <status> [youtube-url]                Siap review | Disetujui | Sudah upload
  daftar <day>                                           rewrite that day's DAFTAR.md

A project is video-projects/recut-shorts/<day>/kerja/<VID-ID>-<slug>/ and video.json holds every
per-video decision (script, anchors, camera, title). Everything else is derived from it.
"""
import datetime, difflib, html, json, math, os, re, shutil, subprocess, sys, urllib.request, wave
from pathlib import Path

KIT = Path(__file__).resolve().parents[4]
SERIES = KIT / "video-projects" / "recut-shorts"
TTS_PY = KIT / ".venv-tts" / "Scripts" / "python.exe"
SR = 48000
LINE_GAP = 0.6                      # silence between lines in the joined take; plan.py removes it again
FONT_URL = "https://cdn.jsdelivr.net/npm/@fontsource/montserrat@5.0.8/files/montserrat-latin-{w}-normal.woff2"
STATUSES = ("Dikerjakan", "Siap review", "Disetujui", "Sudah upload")


# ---------------------------------------------------------------- helpers
def ff(*args, cwd=None):
    subprocess.run(["ffmpeg", "-v", "error", "-y", *map(str, args)], check=True, cwd=cwd)


def probe(path, entries="format=duration:stream=codec_type,width,height,r_frame_rate"):
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", entries, "-of", "json", str(path)],
                         check=True, capture_output=True, text=True).stdout
    return json.loads(out)


def npx(*args, cwd, env=None):
    subprocess.run([shutil.which("npx") or "npx", *map(str, args)], check=True, cwd=cwd,
                   env={**os.environ, **(env or {})})


def project(arg):
    p = Path(arg).resolve()
    if not (p / "video.json").exists():
        raise SystemExit(f"{p} has no video.json")
    return p


def load(p): return json.loads((p / "video.json").read_text(encoding="utf8"))
def save(p, v): (p / "video.json").write_text(json.dumps(v, indent=1, ensure_ascii=False) + "\n", encoding="utf8")
def edl(p): return json.loads((p / "build/edl.json").read_text(encoding="utf8"))
def day_dir(p): return p.parent.parent


NUMS = ("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen "
        "sixteen seventeen eighteen nineteen twenty").split()


def norm_words(text):
    # Whisper writes "10" where the script says "ten"; compare both as words.
    return [NUMS[int(w)] if w.isdigit() and int(w) < len(NUMS) else w
            for w in re.findall(r"[a-z0-9']+", text.lower().replace("-", " "))]


def lufs_of(path):
    # Integrated loudness (gated, so silence does not count); -70 for a silent file.
    r = subprocess.run(["ffmpeg", "-hide_banner", "-i", str(path), "-af", "ebur128", "-f", "null", "-"],
                       capture_output=True, text=True).stderr
    m = re.search(r"I:\s+(-?[\d.]+|-inf) LUFS", r[r.rfind("Summary:"):])
    return max(-70.0, float(m.group(1))) if m and m.group(1) != "-inf" else -70.0


def bed_gain(game, voice, rel):
    """dB to put the game's typical level `rel` dB under the voice's typical level, measured on 100 ms
    windows. Integrated LUFS is ruled by short loud hits and left the ambience inaudible. The gain is
    capped so the game's loudest 5% stays within 6 dB of the voice (a screamer must not bury a line)."""
    import numpy as np
    def windows(path):
        x = np.frombuffer(subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-ac", "1", "-ar", "16000",
                                          "-f", "f32le", "-"], check=True, capture_output=True).stdout, np.float32)
        x = x[: len(x) - len(x) % 1600].reshape(-1, 1600)
        return 20 * np.log10(np.sqrt((x ** 2).mean(1)) + 1e-9)
    v, g = windows(voice), windows(game)
    v, g = v[v > -45], g[g > -60]
    if not len(v) or not len(g):
        return 0.0
    vm = float(np.median(v))
    return round(max(-24.0, min(18.0, vm + rel - float(np.median(g)), vm + 6 - float(np.percentile(g, 95)))), 2)


def wav_len(path):
    with wave.open(str(path)) as w:
        return w.getnframes() / w.getframerate()


def transcribe(path, language="en", vad=False):
    import numpy as np
    from faster_whisper import WhisperModel
    # Decode with ffmpeg ourselves: faster-whisper's own decoder breaks whenever PyAV changes its API.
    pcm = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-vn", "-ac", "1", "-ar", "16000", "-f", "f32le", "-"],
                         check=True, capture_output=True).stdout
    m = WhisperModel("small", device="cpu", compute_type="int8")
    segs, _ = m.transcribe(np.frombuffer(pcm, np.float32), word_timestamps=True, language=language, vad_filter=vad)
    segs = list(segs)
    return segs, [{"w": w.word, "s": round(w.start, 3), "e": round(w.end, 3)} for s in segs for w in s.words]


# ---------------------------------------------------------------- new + map
def cmd_new(vid, slug, url, day=None):
    day = day or datetime.date.today().isoformat()
    if not re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)*", slug):
        raise SystemExit("slug: lowercase kebab-case")
    p = SERIES / day / "kerja" / f"{vid}-{slug}"
    if p.exists():
        raise SystemExit(f"already exists: {p}")
    for d in ("source", "assets/fonts", "assets/vo", "build", "renders", "qa", "analysis"):
        (p / d).mkdir(parents=True, exist_ok=True)
    (SERIES / day / "UPLOAD").mkdir(parents=True, exist_ok=True)

    shared = SERIES / "_shared" / "fonts"; shared.mkdir(parents=True, exist_ok=True)
    for w in (700, 900):
        f = shared / f"montserrat-{w}.woff2"
        if not f.exists():
            urllib.request.urlretrieve(FONT_URL.format(w=w), f)
        shutil.copy(f, p / "assets/fonts" / f.name)
    shutil.copy(KIT / "node_modules/gsap/dist/gsap.min.js", p / "assets/gsap.min.js")
    (p / "hyperframes.json").write_text(json.dumps({
        "$schema": "https://hyperframes.heygen.com/schema/hyperframes.json",
        "registry": "https://raw.githubusercontent.com/heygen-com/hyperframes/main/registry",
        "paths": {"blocks": "compositions", "components": "compositions/components", "assets": "assets"}}, indent=2) + "\n")

    subprocess.run([sys.executable, "-m", "yt_dlp", "-q", "-f", "bv*+ba/b", "--merge-output-format", "mp4",
                    "--write-info-json", "-o", "source/src.%(ext)s", url], check=True, cwd=p)
    info = json.loads((p / "source/src.info.json").read_text(encoding="utf8"))
    v = [s for s in probe(p / "source/src.mp4")["streams"] if s["codec_type"] == "video"][0]
    num, den = map(int, v["r_frame_rate"].split("/"))
    fps = 60 if num / den > 45 else 30
    (p / "meta.json").write_text(json.dumps({"id": "recut", "name": slug, "width": 1080, "height": 1920, "fps": fps}, indent=2) + "\n")
    handle = info.get("uploader_id") or ""
    save(p, {
        "id": vid, "slug": slug, "status": "Dikerjakan", "youtube_url": "",
        "title": "", "description": "", "hashtags": ["#shorts"],
        "source": {"url": url, "title": info.get("title"), "creator": info.get("channel") or info.get("uploader"),
                   "handle": handle if handle.startswith("@") else f"@{handle}", "file": "source/src.mp4",
                   "duration": info.get("duration"), "size": [v["width"], v["height"]]},
        "fps": fps, "crop": f"{v['width']}:{v['height']}:0:0",
        "voice": {"name": "am_eric", "speed": 1.15},
        "events_src": {}, "lines": [], "anchors": [], "camera_src": [], "punch_free": [],
        "emphasis": [], "emphasis_once": [], "game_rel_db": -6, "game_audio_cut": "end", "sfx": [],
        "caption_max_end": {}, "tail": 0.45,
    })
    print(f"created {p}")
    cmd_map(p)


def cmd_map(p):
    v = load(p); src = p / v["source"]["file"]
    # Exact 4 fps through the fps filter (fast seeking is 0.5-1 s off on YouTube AV1), time burnt in.
    for old in (p / "analysis").glob("map_*.png"): old.unlink()
    ff("-i", src, "-vf", "fps=4,scale=180:-2,drawtext=fontfile='C\\:/Windows/Fonts/arialbd.ttf':"
       "text='%{pts\\:flt}':x=6:y=6:fontsize=22:fontcolor=yellow:box=1:boxcolor=black@0.6,tile=8x6",
       p / "analysis/map_%02d.png")
    r = subprocess.run(["ffmpeg", "-i", str(src), "-vf", "select='gt(scene,0.3)',showinfo", "-f", "null", "-"],
                       capture_output=True, text=True)
    cuts = [round(float(m), 2) for m in re.findall(r"pts_time:([\d.]+)", r.stderr)]
    # Whisper invents words in music ("Sniper", "..."): VAD first, then keep only confident segments with letters.
    segs, _ = transcribe(src, language=None, vad=True)
    speech = [f"[{s.start:6.2f}-{s.end:6.2f}] {s.text.strip()}" for s in segs
              if s.no_speech_prob < 0.6 and s.avg_logprob > -1.0 and re.search(r"[A-Za-z]{2}", s.text)]
    (p / "analysis/map.txt").write_text("scene cuts: " + " ".join(map(str, cuts)) + "\n\nspeech:\n" + "\n".join(speech) + "\n",
                                        encoding="utf8")
    print("sheets:", ", ".join(x.name for x in sorted((p / "analysis").glob("map_*.png"))))
    print("scene cuts:", cuts)
    print("speech:", *speech or ["(none)"], sep="\n  ")


# ---------------------------------------------------------------- voice
def cmd_vo(p, only=None):
    v = load(p); d = p / "assets/vo/lines"; d.mkdir(parents=True, exist_ok=True)
    env = {"HYPERFRAMES_PYTHON": str(TTS_PY)}
    for ln in v["lines"]:
        if only and ln["id"] not in only:
            continue
        (d / f"{ln['id']}.txt").write_text(ln.get("say", ln["text"]), encoding="utf8")
        # One call per line: Kokoro ignores "..." and paragraph breaks inside a longer text.
        npx("hyperframes", "tts", d / f"{ln['id']}.txt", "--voice", v["voice"]["name"], "--speed", v["voice"]["speed"],
            "--output", d / f"{ln['id']}.wav", cwd=p, env=env)
    ff("-f", "lavfi", "-i", "anullsrc=r=24000:cl=mono", "-t", LINE_GAP, d / "gap.wav")
    (d / "list.txt").write_text("".join(f"file '{ln['id']}.wav'\nfile 'gap.wav'\n" for ln in v["lines"]))
    ff("-f", "concat", "-safe", "0", "-i", d / "list.txt", "-ar", 24000, "-ac", 1, p / "assets/vo/vo.wav")
    _, words = transcribe(p / "assets/vo/vo.wav")
    (p / "assets/vo/words.json").write_text(json.dumps(words, indent=0), encoding="utf8")
    # Each line must come back word for word; a miss is usually a mispronunciation ("andesite" -> "anocyte").
    t = 0.0
    for ln in v["lines"]:
        dur = wav_len(d / f"{ln['id']}.wav")
        heard = " ".join(w["w"] for w in words if t < w["e"] - 0.05 and w["e"] <= t + dur + 0.1)
        ratio = difflib.SequenceMatcher(None, norm_words(ln["text"]), norm_words(heard)).ratio()
        print(f"{ln['id']} {dur:5.2f}s {'ok ' if ratio > 0.97 else 'CHECK'} {heard.strip()}")
        t += dur + LINE_GAP


# ---------------------------------------------------------------- plan (fast cut)
def cmd_plan(p):
    """Lines back to back with short gaps; anchors pin source moments to spoken words. Between anchors the
    footage is retimed; past max_speed it becomes a jump cut (first half, cut, into the next anchor), and
    each jump cut gets a small zoom change, the way an editor hides a cut."""
    v = load(p)
    FPS = v["fps"]
    cut_cfg = v.get("cut", {})
    MAX_SPEED, CUT_SPEED, MIN_SPEED = cut_cfg.get("max_speed", 1.8), cut_cfg.get("cut_speed", 1.3), cut_cfg.get("min_speed", 0.4)
    ZOOM = cut_cfg.get("zoom", 1.08)
    WORDS = json.loads((p / "assets/vo/words.json").read_text(encoding="utf8"))

    span, t = {}, 0.0
    for ln in v["lines"]:
        d = wav_len(p / f"assets/vo/lines/{ln['id']}.wav")
        span[ln["id"]] = (t, t + d); t += d + LINE_GAP

    lines, words, out = [], {}, 0.0
    for ln in v["lines"]:
        i = ln["id"]; a, b = span[i]
        ws = [w for w in WORDS if a < w["e"] - 0.05 and w["e"] <= b + 0.1]
        ta, tb = max(a, ws[0]["s"] - 0.04), min(b, ws[-1]["e"] + 0.08)
        out += ln.get("gap", 0)
        at = round(out, 3)
        words[i] = [{"t": w["w"].strip(" .,?!").lower(), "s": at + max(w["s"], ta + 0.04) - ta, "e": at + w["e"] - ta} for w in ws]
        lines.append({"id": i, "take": [round(ta, 3), round(tb, 3)], "at": at, "text": ln["text"]})
        out = at + tb - ta
    line = {l["id"]: l for l in lines}
    DUR = round(line[lines[-1]["id"]]["at"] + lines[-1]["take"][1] - lines[-1]["take"][0] + v.get("tail", 0.45), 3)
    named = {"end": DUR}
    segs = []

    def to_out(src_t):
        for s in segs:
            a, b = s["src"]
            if src_t < a:
                return s["out"][0]       # inside a skipped stretch: the next segment's first frame
            if src_t <= b:
                return s["out"][0] + (src_t - a) / s["speed"]
        return DUR

    def T(ref):
        """Edit time of a reference: 4.2 | "C<" line start | "D>" line end | "A:minecraft" word start |
        "D:another@1#e" second "another", its end | "src=2.45" source time | "end" | "cut", each +/-offset."""
        if isinstance(ref, (int, float)):
            return ref
        m = re.fullmatch(r"(.*?)([+-]\d*\.?\d+)?", ref)
        base, plus = m.group(1), float(m.group(2) or 0)
        if base in named: x = named[base]
        elif base.startswith("src="): x = to_out(float(base[4:]))
        elif base.endswith("<"): x = line[base[:-1]]["at"]
        elif base.endswith(">"):
            l = line[base[:-1]]; x = l["at"] + l["take"][1] - l["take"][0]
        else:
            m2 = re.fullmatch(r"(\w+):([^@#]+)(?:@(\d+))?(?:#([se]))?", base)
            if not m2:
                raise SystemExit(f"bad reference {ref!r}")
            i, word, n, edge = m2.group(1), m2.group(2).lower(), int(m2.group(3) or 0), m2.group(4) or "s"
            hits = [w for w in words[i] if w["t"] == word]
            if len(hits) <= n:
                raise SystemExit(f"{ref!r}: line {i} has {len(hits)} x {word!r} ({' '.join(w['t'] for w in words[i])})")
            x = hits[n][edge]
        return x + plus

    # Anchors -> segments.  Times snap to the frame grid so segment lengths are whole frames.
    q = lambda x: round(x * FPS) / FPS
    cuts = []
    anchors = [(T(r), s) for r, s in v["anchors"]]
    # Optional: two anchors closer than min_seg would leave a sliver that reads as a glitch. Keep the
    # later one (usually the next line's start, i.e. the new scene) and drop the earlier one.
    min_seg = cut_cfg.get("min_seg", 0)
    if min_seg:
        kept = [anchors[0]]
        for a in anchors[1:]:
            if q(a[0]) - q(kept[-1][0]) < min_seg and len(kept) > 1:
                kept[-1] = a
            else:
                kept.append(a)
        anchors = kept
    for (o0, s0), (o1, s1) in zip(anchors, anchors[1:]):
        o0, o1 = q(o0), q(o1)
        dur = o1 - o0
        if dur <= 0:
            raise SystemExit(f"anchors out of order at {o0:.3f} (source {s0})")
        speed = (s1 - s0) / dur
        if speed <= MAX_SPEED:
            segs.append({"src": [s0, s1], "speed": max(speed, MIN_SPEED), "out": [o0, o1]})
            continue
        if dur < 0.5:                                      # short: hold this shot, hard cut onto the next anchor
            segs.append({"src": [s0, s0 + dur * CUT_SPEED], "speed": CUT_SPEED, "out": [o0, o1]})
            cuts.append(round(o1, 4))
            continue
        h = q(dur / 2)                                     # jump cut halfway through the interval
        segs.append({"src": [s0, s0 + h * CUT_SPEED], "speed": CUT_SPEED, "out": [o0, o0 + h]})
        segs.append({"src": [s1 - (dur - h) * CUT_SPEED, s1], "speed": CUT_SPEED, "out": [o0 + h, o1]})
        cuts.append(round(o0 + h, 4))
    for s in segs:
        s["speed"] = round((s["src"][1] - s["src"][0]) / (s["out"][1] - s["out"][0]), 5)
        s["src"] = [round(s["src"][0], 4), round(s["src"][1], 4)]
        s["out"] = [round(s["out"][0], 4), round(s["out"][1], 4)]

    # Camera, keyed in source time: [src, centre x in plate px, scale, ease?].
    camera, last = [], -1
    for k in v["camera_src"] or [[0, 540, 1]]:
        t = round(max(to_out(k[0]), last + 0.02), 3); last = t
        camera.append({"t": t, "cx": k[1], "s": k[2], **({"ease": k[3]} if len(k) > 3 else {})})

    # Zoom cuts alternate 1.0 / ZOOM on jump cuts, never inside a punch-free zone (punch-ins, final push).
    zones = [(T(a), T(b)) for a, b in v["punch_free"]]
    punch, s = [], 1.0
    for c in sorted(cuts + [round(z0, 4) for z0, _ in zones]):
        zone = next((z for z in zones if z[0] - 1e-3 <= c < z[1]), None)
        if zone:
            if abs(c - zone[0]) < 1e-3 and s != 1.0:   # back to 1.0 as the zone starts
                s = 1.0; punch.append({"t": c, "s": s})
            continue
        s = ZOOM if s == 1.0 else 1.0
        punch.append({"t": c, "s": s})

    named["cut"] = round(T(v["game_audio_cut"]), 3)
    src = v["source"]
    e = {
        "source": src["file"], "crop": v["crop"], "grade": v.get("grade", ""), "fps": FPS, "duration": DUR,
        "plate": "assets/plate.mp4",
        "segments": [{"src": s["src"], "speed": s["speed"]} for s in segs],
        "game_rel_db": v.get("game_rel_db", -6), "game_audio_cut": named["cut"],
        "camera": camera, "punch": punch,
        "caption_max_end": {k: round(T(r), 3) for k, r in v.get("caption_max_end", {}).items()},
        "sfx": [{**x, "at": round(T(x["at"]), 3), **({"until": round(T(x["until"]), 3)} if "until" in x else {})} for x in v["sfx"]],
        "emphasis": v["emphasis"], "emphasis_once": v["emphasis_once"], "caption_top": v.get("caption_top", 1130),
        "credit": f"Footage: {src['creator']} ({src['handle']}) on YouTube", "title": v.get("title") or v["slug"],
        "vo": {"file": "assets/vo/vo.wav", "words": "assets/vo/words.json",
               "voice": f"Kokoro-82M (local, free), {v['voice']['name']} at {v['voice']['speed']}x, one call per line",
               "lines": lines},
    }
    (p / "build/edl.json").write_text(json.dumps(e, indent=1), encoding="utf8")
    print(f"duration {DUR:.2f}s, {len(segs)} segments, {len(cuts)} jump cuts, {len(punch)} zoom cuts")
    for s in segs:
        print(f"  out {s['out'][0]:6.2f}-{s['out'][1]:6.2f}  src {s['src'][0]:6.2f}-{s['src'][1]:6.2f}  x{s['speed']:.2f}")
    print("lines:", " ".join(f"{l['id']}@{l['at']:.2f}" for l in lines))


# ---------------------------------------------------------------- build: plate, audio, captions
def seg_frames(E, seg):
    # Every segment is a whole number of output frames, so many short cuts can't drift off the audio.
    a, b = seg["src"]
    return max(1, round((b - a) / seg["speed"] * E["fps"]))


def build_plate(p, E):
    parts, labels = [], []
    for i, seg in enumerate(E["segments"]):
        a, b = seg["src"]
        parts.append(f"[0:v]trim={a}:{b},setpts=(PTS-STARTPTS)/{seg['speed']},"
                     f"crop={E['crop']},{E['grade'] + ',' if E.get('grade') else ''}fps={E['fps']},tpad=stop_mode=clone:stop_duration=0.2,"
                     f"trim=end_frame={seg_frames(E, seg)},setpts=PTS-STARTPTS[v{i}]")
        labels.append(f"[v{i}]")
    graph = ";".join(parts) + ";" + "".join(labels) + f"concat=n={len(labels)}:v=1:a=0,format=yuv420p[v]"
    ff("-i", E["source"], "-filter_complex", graph, "-map", "[v]", "-c:v", "libx264", "-preset", "slow",
       "-crf", "12", "-g", "30", "-movflags", "+faststart", "-t", E["duration"], E["plate"], cwd=p)


def write_wav(path, x):
    import numpy as np
    x = np.clip(x, -1, 1)
    st = np.stack([x, x], 1) if x.ndim == 1 else x
    with wave.open(str(path), "wb") as w:
        w.setnchannels(2); w.setsampwidth(2); w.setframerate(SR)
        w.writeframes((st * 32767).astype(np.int16).tobytes())


def sfx_drop(_dur=None):
    # Low thump: a falling sine with a soft attack, plus a short band of filtered noise for the "give".
    import numpy as np
    d = 1.1; t = np.arange(int(d * SR)) / SR
    f = 34 + 56 * np.exp(-t * 7)
    body = np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t * 3.2) * (1 - np.exp(-t * 180))
    rng = np.random.default_rng(7)
    n = rng.standard_normal(len(t))
    n = np.convolve(n, np.ones(60) / 60, "same") * np.exp(-t * 14) * 0.5
    return (body + n) * 0.9


def sfx_crickets(dur):
    # Two field crickets at different rates, each chirp a few 4-5 kHz pulses, with a little air.
    import numpy as np
    t = np.arange(int(dur * SR)) / SR
    out = np.zeros_like(t)
    rng = np.random.default_rng(3)
    for carrier, period, pulses, gain, phase in ((4600, 0.78, 3, 1.0, 0.10), (4150, 1.07, 4, 0.55, 0.45)):
        start = phase
        while start < dur:
            for k in range(pulses):
                s = start + k * 0.032
                idx = (t >= s) & (t < s + 0.022)
                tt = t[idx] - s
                out[idx] += gain * np.sin(2 * np.pi * carrier * tt) * np.sin(np.pi * tt / 0.022) ** 2
            start += period * (1 + rng.uniform(-0.06, 0.06))
    air = np.convolve(rng.standard_normal(len(t)), np.ones(8) / 8, "same") * 0.015
    fade = np.minimum(1, t / 0.6) * np.minimum(1, (dur - t) / 0.4)
    return (out * 0.3 + air) * fade


SFX = {"drop": sfx_drop, "crickets": sfx_crickets}


def build_audio(p, E):
    import numpy as np
    stems = p / "assets/stems"; stems.mkdir(parents=True, exist_ok=True)
    dur = E["duration"]

    # Game audio, retimed with the same segments (pitch kept by atempo), cut to silence on the reveal.
    parts, labels = [], []
    for i, seg in enumerate(E["segments"]):
        a, b = seg["src"]
        # atempo takes 0.5-100 and fails on tiny inputs; slower or tiny segments keep their sound
        # unstretched (padded to length), which also beats a smeared 0.3x stretch.
        sp, tempo = seg["speed"], ""
        if sp >= 0.5 and b - a >= 0.1 and sp != 1:
            tempo = f",atempo={sp}"
        d = seg_frames(E, seg) / E["fps"]  # same length as the picture segment; 6 ms fades so jump cuts don't click
        parts.append(f"[0:a]atrim={a}:{b},asetpts=PTS-STARTPTS,aresample={SR}{tempo},apad,atrim=0:{d},"
                     f"afade=t=in:d=0.006,afade=t=out:st={d - 0.006}:d=0.006[a{i}]")
        labels.append(f"[a{i}]")
    cut = E["game_audio_cut"]
    graph = (";".join(parts) + ";" + "".join(labels) + f"concat=n={len(labels)}:v=0:a=1,"
             f"afade=t=out:st={cut - 0.12}:d=0.12,apad,atrim=0:{dur}[g]")
    ff("-i", E["source"], "-filter_complex", graph, "-map", "[g]", "-ac", "2", "-ar", SR, stems / "game.wav", cwd=p)

    # Voice: each line cut from the joined take and placed at its beat.
    vo = E["vo"]; parts, labels = [], []
    for i, ln in enumerate(vo["lines"]):
        a, b = ln["take"]
        d = int(round(ln["at"] * 1000))
        parts.append(f"[0:a]atrim={a}:{b},asetpts=PTS-STARTPTS,aresample={SR},"
                     f"afade=t=in:d=0.015,afade=t=out:st={b - a - 0.04}:d=0.04,adelay={d}|{d}[l{i}]")
        labels.append(f"[l{i}]")
    graph = ";".join(parts) + ";" + "".join(labels) + f"amix=inputs={len(labels)}:normalize=0,apad,atrim=0:{dur}[v]"
    ff("-i", vo["file"], "-filter_complex", graph, "-map", "[v]", "-ac", "2", "-ar", SR, stems / "vo.wav", cwd=p)

    bed = np.zeros(int(dur * SR))
    for s in E["sfx"]:
        x = SFX[s["id"]](s.get("until", dur) - s["at"]) * 10 ** (s["gain_db"] / 20)
        i0 = int(s["at"] * SR); bed[i0:i0 + len(x)] += x[: len(bed) - i0]
    write_wav(stems / "sfx.wav", bed)

    # Mix: voice cleaned and levelled, game ducked under it, then the master to -14 LUFS / -1.5 dBTP.
    # The game bed sits game_rel_db (default -6) under the voice's typical level, whatever the source's
    # own level, and is ducked only a few dB: ~13-17 dB under the voice while it speaks, back up in the
    # gaps. The user wants the original sound present; the old fixed -6 dB and a deep duck left it
    # ~32 dB under the voice, which sounded flat.
    gain = bed_gain(stems / "game.wav", stems / "vo.wav", E.get("game_rel_db", -6))
    mix = (
        "[1:a]highpass=f=70,acompressor=threshold=-20dB:ratio=3:attack=5:release=120:makeup=2,"
        "asplit=2[vo][key];"
        f"[0:a]volume={gain:.2f}dB[gm];"
        "[gm][key]sidechaincompress=threshold=0.08:ratio=3:attack=30:release=400:makeup=1[gd];"
        "[gd][vo][2:a]amix=inputs=3:normalize=0[m]"
    )
    ff("-i", stems / "game.wav", "-i", stems / "vo.wav", "-i", stems / "sfx.wav", "-filter_complex", mix,
       "-map", "[m]", "-ar", SR, "-ac", "2", stems / "premaster.wav")
    # Measure, then one linear gain to -14 LUFS and a limiter for the peaks. Dynamic loudnorm
    # drifted by 1.5 LU on a short clip that ends loud (a horror screamer). The limiter runs 4x
    # oversampled so inter-sample peaks stay under -1.5 dBTP after AAC (VID-65 hit -0.9 at 48 kHz).
    lufs = lufs_of(stems / "premaster.wav")
    ff("-i", stems / "premaster.wav", "-af",
       f"volume={-14 - lufs:.2f}dB,aresample={SR * 4},"
       f"alimiter=limit={10 ** (-3 / 20):.4f}:attack=2:release=60:level=false,aresample={SR}",
       "-ar", SR, "-ac", "2", p / "assets/mix.wav")


def build_captions(p, E):
    words = json.loads((p / E["vo"]["words"]).read_text(encoding="utf8"))
    emph = set(E["emphasis"]); once = set(E["emphasis_once"]); used = set()
    caps = []
    for ln in E["vo"]["lines"]:
        a, b = ln["take"]; off = ln["at"] - a
        line = [w for w in words if a < w["e"] - 0.05 and w["e"] <= b + 0.1]  # by word end: starts can hide a pause
        group = []
        for w in line:
            txt = w["w"].strip().strip(".,").replace("10", "ten")
            if txt.startswith("-") and group:  # Whisper splits "pull-ups" into "pull" + "-ups"
                group[-1]["t"] += txt; group[-1]["e"] = w["e"] + off; continue
            # Whisper folds a leading pause into the first word; the line clip starts where speech does.
            group.append({"t": txt, "s": max(w["s"], a + 0.07) + off, "e": w["e"] + off})
        # Short function words ride with the next word so nothing flashes for one frame;
        # when the next word is short too, the first one closes the previous phrase ("way in" / "is through").
        merged, carry = [], None
        for i, g in enumerate(group):
            if carry:
                g = {"t": carry["t"] + " " + g["t"], "s": carry["s"], "e": g["e"]}; carry = None
            short = len(g["t"]) <= 2 or (g["e"] - g["s"] < 0.14 and len(g["t"]) <= 4)
            nxt_short = i + 1 < len(group) and len(group[i + 1]["t"]) <= 2
            if short and nxt_short and merged and " " not in g["t"]:
                merged[-1] = {"t": merged[-1]["t"] + " " + g["t"], "s": merged[-1]["s"], "e": g["e"]}; continue
            if short:
                carry = g; continue
            merged.append(g)
        if carry:
            merged[-1] = {"t": merged[-1]["t"] + " " + carry["t"], "s": merged[-1]["s"], "e": carry["e"]}
        merged[0]["t"] = merged[0]["t"][:1].upper() + merged[0]["t"][1:]  # ASR of a joined take loses sentence case
        for i, g in enumerate(merged):
            nxt = merged[i + 1]["s"] if i + 1 < len(merged) else g["e"] + 0.30
            end = min(nxt, max(g["e"] + 0.12, g["s"] + 0.22))
            if i + 1 < len(merged) and merged[i + 1]["s"] - g["e"] < 0.35:
                end = nxt  # keep words continuous inside a phrase
            keys = {k.lower().strip("?!") for k in g["t"].split()}
            hot = bool(keys & emph)
            for k in keys & once:
                if k in used: hot = False
                used.add(k)
            caps.append({"text": g["t"], "start": round(g["s"], 3), "end": round(end, 3), "hot": hot})
    (p / "build/captions.json").write_text(json.dumps(caps, indent=1), encoding="utf8")
    for c in caps:
        print(f"{c['start']:6.2f}-{c['end']:6.2f} {'*' if c['hot'] else ' '} {c['text']}")


def cmd_build(p, what="all"):
    E = edl(p)
    if what in ("plate", "all"): build_plate(p, E)
    if what in ("audio", "all"): build_audio(p, E)
    if what in ("captions", "all"): build_captions(p, E)


# ---------------------------------------------------------------- compose
def cmd_compose(p):
    E = edl(p)
    caps = json.loads((p / "build/captions.json").read_text(encoding="utf8"))
    DUR = E["duration"]
    cw, ch = map(int, E["crop"].split(":")[:2])
    K = 1920 / ch                       # plate height -> frame height
    PLATE_W = round(cw * K, 1)
    if PLATE_W < 1080:
        raise SystemExit(f"crop {cw}x{ch} is narrower than 9:16; widen it or crop less height")

    def pan_x(cx):
        return round(min(0, max(1080 - PLATE_W, 540 - cx * K)), 1)

    def cap_size(text):
        # Montserrat Black is ~0.74em per character; keep every caption inside x=90..990.
        return min(118, int(880 / (0.74 * max(len(text), 1))))

    caps[0]["start"] = 0.0  # the first frame already carries the first word
    for c in caps:
        c["end"] = min(c["end"], E.get("caption_max_end", {}).get(c["text"], c["end"]))
    cap_divs = []
    for i, c in enumerate(caps):
        cls = "cap hot clip" if c["hot"] else "cap clip"
        cap_divs.append(
            # End half a frame early: a clip whose end equals the next start is drawn on that shared frame too.
            f'  <div id="c{i}" class="{cls}" data-start="{c["start"]:.3f}" data-duration="{c["end"] - c["start"] - 0.008:.3f}" '
            f'data-track-index="3" style="font-size:{cap_size(c["text"])}px">{html.escape(c["text"])}</div>')

    cam = E["camera"]
    cam_js = []
    for a, b in zip(cam, cam[1:]):
        d = round(b["t"] - a["t"], 3); ease = b.get("ease", "power2.inOut")
        if b["cx"] != a["cx"]:
            cam_js.append(f"  tl.to('#pan', {{ x: {pan_x(b['cx'])}, duration: {d}, ease: '{ease}' }}, {a['t']});")
        if b["s"] != a["s"]:
            cam_js.append(f"  tl.to('#zoom', {{ scale: {b['s']}, duration: {d}, ease: '{ease}' }}, {a['t']});")
    ring = ",".join(f"{round(7 * math.cos(a * 0.3927), 1)}px {round(7 * math.sin(a * 0.3927), 1)}px 0 #000" for a in range(16))

    page = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>{html.escape(E["title"])}</title>
<script src="assets/gsap.min.js"></script>
<style>
@font-face{{font-family:'Montserrat';font-weight:900;src:url(assets/fonts/montserrat-900.woff2) format('woff2')}}
@font-face{{font-family:'Montserrat';font-weight:700;src:url(assets/fonts/montserrat-700.woff2) format('woff2')}}
*{{box-sizing:border-box}}
html,body{{margin:0;width:1080px;height:1920px;overflow:hidden;background:#000}}
#root{{position:relative;width:1080px;height:1920px;overflow:hidden;background:#000}}
/* Virtual camera: #zoom scales about the frame centre, #punch is the instant zoom on jump cuts,
   #pan slides the {PLATE_W}px-wide plate. */
#zoom,#punch{{position:absolute;inset:0;transform-origin:540px 960px}}
#pan{{position:absolute;left:0;top:0;width:{PLATE_W}px;height:1920px}}
#pan video{{position:absolute;left:0;top:0;width:{PLATE_W}px;height:1920px;object-fit:fill}}
/* One word (or a short pair) at a time, centred under the crosshair. */
.cap{{position:absolute;left:60px;right:60px;top:{E.get("caption_top", 1130)}px;text-align:center;
  font-family:'Montserrat',sans-serif;font-weight:900;line-height:1.05;color:#fff;letter-spacing:-0.5px;
  transform-origin:50% 60%;white-space:nowrap;
  text-shadow:{ring},0 9px 14px rgba(0,0,0,.55)}}
.cap.hot{{color:#ff3434}}
#credit{{position:absolute;left:64px;top:206px;font:700 30px/1 'Montserrat',sans-serif;color:rgba(255,255,255,.78);
  text-shadow:0 2px 3px rgba(0,0,0,.85),0 0 10px rgba(0,0,0,.45)}}
</style></head><body>
<div id="root" data-composition-id="recut" data-start="0" data-duration="{DUR}" data-width="1080" data-height="1920">
  <div id="zoom"><div id="punch"><div id="pan">
    <video id="plate" data-start="0" data-duration="{DUR}" data-track-index="0" src="{E['plate']}" muted playsinline></video>
  </div></div></div>

{chr(10).join(cap_divs)}

  <div id="credit" class="clip" data-start="0" data-duration="{DUR}" data-track-index="4">{html.escape(E["credit"])}</div>

  <audio id="mix" data-start="0" data-duration="{DUR}" data-track-index="10" src="assets/mix.wav" data-volume="1"></audio>
</div>
<script>
(function () {{
  const tl = gsap.timeline({{ paused: true }});
  gsap.set('#pan', {{ x: {pan_x(cam[0]['cx'])} }});
  gsap.set('#zoom', {{ scale: {cam[0]['s']} }});
  gsap.set('#punch', {{ scale: 1 }});
{chr(10).join(f"  tl.set('#punch', {{ scale: {q['s']} }}, {q['t']});" for q in E.get('punch', []))}
{chr(10).join(cam_js)}
  // Captions land with a small pop; nothing else moves.
  document.querySelectorAll('.cap').forEach((el) => {{
    tl.fromTo(el, {{ scale: 0.84 }}, {{ scale: 1, duration: 0.1, ease: 'back.out(2.6)' }}, parseFloat(el.dataset.start));
  }});
  tl.set({{}}, {{}}, {DUR});
  window.__timelines = window.__timelines || {{}};
  window.__timelines['recut'] = tl;
}})();
</script></body></html>
"""
    (p / "index.html").write_text(page, encoding="utf8")
    print("index.html:", len(caps), "captions,", len(cam_js), "camera tweens")


# ---------------------------------------------------------------- render + qa
def cmd_render(p, draft=False):
    E = edl(p)
    npx("hyperframes", "lint", cwd=p)
    out = p / "renders" / ("draft.mp4" if draft else "final.mp4")
    if out.exists():
        arch = p / "renders/archive"; arch.mkdir(exist_ok=True)
        out.rename(arch / f"{out.stem}-{datetime.datetime.now():%Y%m%d-%H%M%S}.mp4")
    npx("hyperframes", "render", "--fps", E["fps"], "--quality", "draft" if draft else "high",
        "-o", out.relative_to(p).as_posix(), "--quiet", cwd=p)
    print("rendered", out)


def frame_sheet(src, times, fps, out, cols=6):
    # Accurate frames by number (select), time burnt in, tiled.
    if not times:
        return
    sel = "+".join(f"eq(n\\,{round(t * fps)})" for t in times)
    rows = math.ceil(len(times) / cols)
    ff("-i", src, "-vf", f"select='{sel}',scale=270:-2,drawtext=fontfile='C\\:/Windows/Fonts/arialbd.ttf':"
       f"text='%{{pts\\:flt}}':x=8:y=8:fontsize=26:fontcolor=yellow:box=1:boxcolor=black@0.6,tile={cols}x{rows}",
       "-fps_mode", "passthrough", "-frames:v", 1, out)


def cmd_qa(p):
    v, E = load(p), edl(p)
    final = p / "renders/final.mp4"
    caps = json.loads((p / "build/captions.json").read_text(encoding="utf8"))
    rep = []
    info = probe(final)
    vs = [s for s in info["streams"] if s["codec_type"] == "video"][0]
    has_audio = any(s["codec_type"] == "audio" for s in info["streams"])
    dur = float(info["format"]["duration"])
    rep.append(f"- File: {vs['width']}x{vs['height']} @ {vs['r_frame_rate']}, {dur:.2f} s, audio {'yes' if has_audio else 'NO'}")
    r = subprocess.run(["ffmpeg", "-hide_banner", "-i", str(final), "-af", "ebur128=peak=true", "-f", "null", "-"],
                       capture_output=True, text=True).stderr
    summ = r[r.rfind("Summary:"):]
    lufs = float(re.search(r"I:\s+(-?[\d.]+) LUFS", summ).group(1))
    peak = float(re.search(r"Peak:\s+(-?[\d.]+) dBFS", summ).group(1))
    rep.append(f"- Loudness {lufs} LUFS (target -14), true peak {peak} dBFS (target <= -1.5)"
               + ("" if abs(lufs + 14) <= 1 and peak <= -1.0 else "  **CHECK**"))
    r = subprocess.run(["ffmpeg", "-hide_banner", "-i", str(final), "-vf", "blackdetect=d=0.05:pix_th=0.05", "-an", "-f", "null", "-"],
                       capture_output=True, text=True).stderr
    blacks = re.findall(r"black_start:([\d.]+)", r)
    rep.append(f"- Black frames: {'none' if not blacks else 'at ' + ', '.join(blacks) + '  **CHECK**'}")
    # Captions: structurally one per frame (each ends 8 ms before the next starts in compose).
    overlaps = [c["text"] for c, n in zip(caps, caps[1:]) if c["end"] - 0.008 > n["start"] + 1e-6]
    rep.append(f"- Captions: {len(caps)}, overlapping pairs: {len(overlaps)}" + (f" {overlaps}  **CHECK**" if overlaps else ""))
    # Re-transcribe the final mix: it must match the script.
    ff("-i", final, "-vn", "-ac", 1, "-ar", 16000, p / "qa/final.wav")
    segs, _ = transcribe(p / "qa/final.wav")
    heard = " ".join(s.text for s in segs)
    script = " ".join(l["text"] for l in v["lines"])
    sm = difflib.SequenceMatcher(None, norm_words(script), norm_words(heard))
    diffs = [f"{' '.join(norm_words(script)[a:b])!r} -> {' '.join(norm_words(heard)[c:d])!r}"
             for op, a, b, c, d in sm.get_opcodes() if op != "equal"]
    rep.append(f"- Re-transcription vs script: {sm.ratio() * 100:.1f}% match" + (f"; differences: {'; '.join(diffs)}" if diffs else ""))
    # Frame sheets for the eye: every anchor word, every caption start.
    frame_sheet(final, [c["start"] + 0.5 / E["fps"] for c in caps][:36], E["fps"], p / "qa/captions-1.png")
    if len(caps) > 36:
        frame_sheet(final, [c["start"] + 0.5 / E["fps"] for c in caps][36:72], E["fps"], p / "qa/captions-2.png")
    hot = [c for c in caps if c["hot"]]
    frame_sheet(final, [c["start"] + 0.1 for c in hot], E["fps"], p / "qa/keywords.png")
    rep.append("- Frame sheets: qa/captions-*.png (each caption start), qa/keywords.png (red key words, +0.1 s)")

    text = "\n".join(rep)
    print(text)
    vf = p / "VERIFY.md"
    old = vf.read_text(encoding="utf8") if vf.exists() else f"# Verify {v['id']}\n\n## Visual review\n- (fill in after looking at the sheets)\n"
    auto = f"<!-- auto:start -->\n## Measured ({datetime.datetime.now():%Y-%m-%d %H:%M})\n{text}\n\nAudio was measured, not listened to.\n<!-- auto:end -->"
    new = re.sub(r"<!-- auto:start -->.*?<!-- auto:end -->", lambda _: auto, old, flags=re.S) if "<!-- auto:start -->" in old else auto + "\n\n" + old
    vf.write_text(new, encoding="utf8")


# ---------------------------------------------------------------- package + daftar
BAD = '<>:"/\\|?*'


def file_name(title):
    name = "".join(ch for ch in title if ch not in BAD and ord(ch) >= 32)
    return re.sub(r"\s+", " ", name).strip(" .")


def cmd_package(p):
    v = load(p)
    title, desc = v["title"].strip(), v["description"].strip()
    if not title or not desc:
        raise SystemExit("video.json needs title and description")
    if len(title) > 100:
        raise SystemExit(f"title is {len(title)} characters; YouTube allows 100")
    if len(title) > 60:
        print(f"warning: title is {len(title)} characters; Shorts feeds cut around 60")
    final = p / "renders/final.mp4"
    up = day_dir(p) / "UPLOAD"; up.mkdir(exist_ok=True)
    name = file_name(title)
    # A changed title would leave the old pair behind: remove the files this video packaged before.
    prev = v.get("packaged_as")
    if prev and prev != name:
        for ext in (".mp4", ".txt"):
            (up / (prev + ext)).unlink(missing_ok=True)
    shutil.copy2(final, up / f"{name}.mp4")
    s = v["source"]
    txt = (f"TITLE\n{title}\n\nDESCRIPTION\n{desc}\n\n"
           f"Original video: {s['creator']} ({s['handle']}) {s['url']}\n{' '.join(v['hashtags'])}\n")
    (up / f"{name}.txt").write_text(txt, encoding="utf8")
    v["packaged_as"] = name
    if v.get("status", "Dikerjakan") == "Dikerjakan":
        v["status"] = "Siap review"
    save(p, v)
    print(f"UPLOAD/{name}.mp4\nUPLOAD/{name}.txt" + ("" if name == title else f"\n(filename drops {BAD!r}; exact title is in the .txt)"))
    cmd_daftar(day_dir(p))


def cmd_status(p, status, url=""):
    if status not in STATUSES:
        raise SystemExit(f"status must be one of {STATUSES}")
    v = load(p); v["status"] = status
    if url: v["youtube_url"] = url
    save(p, v); cmd_daftar(day_dir(p))


def cmd_daftar(day):
    day = Path(day) if Path(day).exists() else SERIES / str(day)
    rows = []
    for vj in sorted(day.glob("kerja/*/video.json")):
        p = vj.parent; v = load(p)
        try:
            dur = f"{float(probe(p / 'renders/final.mp4', 'format=duration')['format']['duration']):.0f} s"
        except Exception:
            dur = "-"
        s = v["source"]
        rows.append(f"| {len(rows) + 1} | {v['id']} | {v['title'] or '(belum ada judul)'} | {dur} | "
                    f"[{s['creator']}]({s['url']}) | {v.get('status', 'Dikerjakan')} | {v.get('youtube_url') or ''} |")
    md = (f"# Recut Shorts, {day.name}\n\nFile siap upload ada di `UPLOAD/` (video + .txt judul dan deskripsi).\n"
          f"Status: Dikerjakan -> Siap review -> Disetujui -> Sudah upload.\n\n"
          "| No | ID | Judul | Durasi | Source | Status | Link YouTube |\n|---|---|---|---|---|---|---|\n" + "\n".join(rows) + "\n")
    (day / "DAFTAR.md").write_text(md, encoding="utf8")
    print(f"{day / 'DAFTAR.md'}: {len(rows)} video")


# ---------------------------------------------------------------- cli
if __name__ == "__main__":
    a = sys.argv[1:]
    if not a or a[0] in ("-h", "--help"):
        print(__doc__); sys.exit(0)
    cmd, rest = a[0], a[1:]
    flag = lambda f: f in rest and (rest.remove(f) or True)
    if cmd == "new":
        day = None
        if "--day" in rest:
            i = rest.index("--day"); day = rest[i + 1]; del rest[i:i + 2]
        cmd_new(*rest, day=day)
    elif cmd == "map": cmd_map(project(rest[0]))
    elif cmd == "vo":
        only = None
        if "--lines" in rest:
            i = rest.index("--lines"); only = set(rest[i + 1].split(",")); del rest[i:i + 2]
        cmd_vo(project(rest[0]), only)
    elif cmd == "plan": cmd_plan(project(rest[0]))
    elif cmd == "build": cmd_build(project(rest[0]), *(rest[1:2] or ["all"]))
    elif cmd == "compose": cmd_compose(project(rest[0]))
    elif cmd == "render":
        draft = flag("--draft"); cmd_render(project(rest[0]), draft)
    elif cmd == "qa": cmd_qa(project(rest[0]))
    elif cmd == "make":
        draft = flag("--draft"); p = project(rest[0])
        cmd_plan(p); cmd_build(p); cmd_compose(p); cmd_render(p, draft)
        if not draft: cmd_qa(p)
    elif cmd == "package": cmd_package(project(rest[0]))
    elif cmd == "status": cmd_status(project(rest[0]), *rest[1:])
    elif cmd == "daftar": cmd_daftar(rest[0])
    else:
        raise SystemExit(f"unknown command {cmd!r}\n{__doc__}")
