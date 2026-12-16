"""Free vertical motion-graphics video renderer for Master Agent.

Deps: Pillow + ffmpeg (imageio-ffmpeg static binary, or system ffmpeg).
Voice: voice_chain clone_hf (hook+CTA only, quota) -> gemini_tts (only
if GEMINI_API_KEY present) -> azure_f0 -> google_free. Status reports
which provider really ran and clone_used honestly; TTS is never labelled
clone. If all fail, soft tone + voice_ok=False. Sized for Render free:
540x960, 10 fps, max ~60s, x264 ultrafast.
"""
import json, math, os, re, shutil, struct, subprocess, threading, time
import urllib.parse, urllib.request, wave
from pathlib import Path
import voice_chain

BASE = Path(__file__).parent
FONT_BOLD = BASE / "fonts" / "NotoSansBengali-Bold.ttf"
FONT_REG = BASE / "fonts" / "NotoSansBengali-Regular.ttf"
FONT_LATIN = BASE / "fonts" / "NotoSans-Bold.ttf"
W, H, FPS = 540, 960, 10
MAX_SCENES = 12
MAX_TOTAL_SEC = 62.0
BG = (13, 16, 32); CARD = (26, 31, 56); ACCENT = (255, 179, 0)
WHITE = (240, 242, 255); MUTED = (170, 178, 205)
EMOTION_STYLES = {
 "energetic": ((255,179,0), "উৎসাহী"),
 "friendly": ((74,222,128), "বন্ধুসুলভ"),
 "surprised": ((192,132,252), "বিস্ময়"),
 "serious": ((248,113,113), "সিরিয়াস/সতর্ক"),
 "happy_cta": ((56,189,248), "হাসিখুশি CTA"),
}
TYPE_LABELS = {"ai_tutorial":"AI টিউটোরিয়াল","news":"খবর/আপডেট","listicle":"লিস্ট/টপ-৫",
 "documentary":"ডকুমেন্টারি","phone_review":"ফোন রিভিউ","advertising":"বিজ্ঞাপন"}

_jobs = {}
_jobs_lock = threading.Lock()


def ffmpeg_path():
    p = shutil.which("ffmpeg")
    if p:
        return p
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        return None


def deps_ok():
    try:
        import PIL  # noqa
    except Exception:
        return False, "Pillow বসানো নেই (requirements.txt install হয়নি)"
    if not ffmpeg_path():
        return False, "ffmpeg পাওয়া যায়নি (imageio-ffmpeg বসানো নেই)"
    if not FONT_BOLD.is_file():
        return False, "Bangla font ফাইল নেই"
    return True, ""


# ---------- script -> scenes ----------
def clean_line(s):
    s = re.sub(r"\[.*?\]", "", s)                 # emotion tags
    s = re.sub(r"[*_`#>]", "", s)
    s = re.sub(r"^\s*[-•\d]+[.)]?\s*", "", s)
    return re.sub(r"\s+", " ", s).strip()


APP_EMOTION_TAG = {"energetic": "হুক", "friendly": "স্বাভাবিক",
                   "surprised": "বিস্ময়", "serious": "সতর্ক",
                   "happy_cta": "উৎসাহ"}

def script_to_scenes_with_emotion(text, emotion=None):
    """Scenes + director emotion tag per scene. [tag] in script wins;
    else app emotion selection; last scene defaults to CTA tag."""
    default_tag = APP_EMOTION_TAG.get(emotion, "স্বাভাবিক")
    raw_lines = []
    for raw in (text or "").splitlines():
        m = re.search(r"\[([^\]]+)\]", raw)
        tag = None
        if m:
            for name in voice_chain.EMOTIONS:
                if m.group(1).strip().startswith(name):
                    tag = name; break
        line = clean_line(raw)
        if len(line) >= 4:
            raw_lines.append((line, tag))
    scenes = script_to_scenes(text)
    out = []
    for i, scene in enumerate(scenes):
        tag = None
        for line, t in raw_lines:
            if t and (line[:30] in scene or scene[:30] in line):
                tag = t; break
        if not tag:
            tag = "উৎসাহ" if i == len(scenes) - 1 and len(scenes) > 1 else default_tag
            if i == 0 and default_tag == "স্বাভাবিক":
                tag = "হুক"
        out.append({"text": scene, "emotion": tag})
    return out

def script_to_scenes(text):
    lines = []
    for raw in (text or "").splitlines():
        line = clean_line(raw)
        if len(line) < 4:
            continue
        if re.match(r"^(script|স্ক্রিপ্ট|voiceover|ভয়েস|scene|দৃশ্য)\s*[:：]?\s*$", line, re.I):
            continue
        # split long lines into sentences
        parts = re.split(r"(?<=[।.!?])\s+", line)
        for p in parts:
            p = p.strip()
            if len(p) >= 4:
                lines.append(p[:220])
    # merge very short lines with previous
    scenes = []
    for line in lines:
        if scenes and len(scenes[-1]) < 40 and len(scenes[-1]) + len(line) < 150:
            scenes[-1] += " " + line
        else:
            scenes.append(line)
    return scenes[:MAX_SCENES]


# ---------- voice (free TTS, honest fallback) ----------
def tts_mp3(text, dest):
    """Google Translate TTS, Bangla. Chunks <=180 chars. Returns True/False."""
    chunks, cur = [], ""
    for word in text.split():
        if len(cur) + len(word) + 1 > 170 and cur:
            chunks.append(cur); cur = word
        else:
            cur = (cur + " " + word).strip()
    if cur:
        chunks.append(cur)
    data = b""
    for c in chunks:
        q = urllib.parse.quote(c)
        url = f"https://translate.google.com/translate_tts?ie=UTF-8&client=tw-ob&q={q}&tl=bn"
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=25) as r:
            chunk = r.read()
        if len(chunk) < 500:
            raise ValueError("tts too small")
        data += chunk
    dest.write_bytes(data)
    return True


def mp3_to_wav(ffmpeg, mp3, wav):
    subprocess.run([ffmpeg, "-y", "-v", "error", "-i", str(mp3),
                    "-ar", "22050", "-ac", "1", str(wav)],
                   check=True, timeout=60)
    with wave.open(str(wav)) as w:
        return w.getnframes() / w.getframerate()


def tone_wav(dest, seconds, rate=22050):
    """Soft background tone when voice failed (labelled honestly in UI)."""
    frames = bytearray()
    n = int(seconds * rate)
    for i in range(n):
        t = i / rate
        v = 0.05 * math.sin(2 * math.pi * 220 * t) + 0.03 * math.sin(2 * math.pi * 330 * t)
        fade = min(1.0, i / (rate * 0.5), (n - i) / (rate * 0.5))
        frames += struct.pack("<h", int(32767 * v * max(0.0, fade)))
    with wave.open(str(dest), "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(rate)
        w.writeframes(bytes(frames))


def pad_wav(src, dest, seconds, rate=22050):
    with wave.open(str(src)) as w:
        frames = w.readframes(w.getnframes())
    want = int(seconds * rate) * 2
    frames = frames[:want].ljust(want, b"\x00")
    with wave.open(str(dest), "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(rate)
        w.writeframes(frames)


def concat_wavs(parts, dest, rate=22050):
    frames = b""
    for p in parts:
        with wave.open(str(p)) as w:
            frames += w.readframes(w.getnframes())
    with wave.open(str(dest), "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(rate)
        w.writeframes(frames)


# ---------- frames ----------
def _word_font(word, size, bold=True):
    from PIL import ImageFont
    latin = re.search(r"[A-Za-z]", word) and not re.search(r"[\u0980-\u09FF]", word)
    path = FONT_LATIN if latin else (FONT_BOLD if bold else FONT_REG)
    return ImageFont.truetype(str(path), int(size))


def _line_width(draw, line, size):
    from PIL import ImageFont
    space = draw.textlength(" ", font=ImageFont.truetype(str(FONT_BOLD), int(size)))
    return sum(draw.textlength(w, font=_word_font(w, size))
               for w in line.split()) + space * max(0, len(line.split()) - 1)


def wrap(draw, text, size, max_w):
    words, lines, cur = text.split(), [], ""
    for word in words:
        trial = (cur + " " + word).strip()
        if _line_width(draw, trial, size) <= max_w or not cur:
            cur = trial
        else:
            lines.append(cur); cur = word
    if cur:
        lines.append(cur)
    return lines


def draw_centered(draw, cx, y, line, size, fill):
    from PIL import ImageFont
    space = draw.textlength(" ", font=ImageFont.truetype(str(FONT_BOLD), int(size)))
    x = cx - _line_width(draw, line, size) / 2
    for w in line.split():
        f = _word_font(w, size)
        draw.text((x, y), w, font=f, fill=fill, anchor="la")
        x += draw.textlength(w, font=f) + space


def scene_base(text, idx, total, accent=ACCENT, emotion_label="", type_label=""):
    from PIL import Image, ImageDraw, ImageFont
    img = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(img)
    # subtle grid dots
    for x in range(30, W, 45):
        for y in range(30, H, 45):
            d.ellipse([x, y, x + 3, y + 3], fill=(30, 36, 64))
    d.rounded_rectangle([28, 150, W - 28, H - 190], radius=28, fill=CARD)
    f_num = ImageFont.truetype(str(FONT_BOLD), 30)
    d.rounded_rectangle([48, 182, 48 + 118, 182 + 52], radius=16, fill=accent)
    d.text((48 + 59, 182 + 27), f"{idx + 1} / {total}", font=f_num,
           fill=(20, 16, 0), anchor="mm")
    if emotion_label or type_label:
        chip = " - ".join(x for x in (type_label, emotion_label) if x)
        f_chip = ImageFont.truetype(str(FONT_BOLD), 24)
        tw = d.textlength(chip, font=f_chip)
        # per-word fonts for Latin words like AI
        d.rounded_rectangle([int(W-48-tw-36), 182, W-48, 234], radius=16, outline=accent, width=3)
        draw_centered(d, W-48-(tw+36)/2, 193, chip, 24, accent)
    size = 46
    while size > 26:
        lines = wrap(d, text, size, W - 130)
        if len(lines) * (size * 1.45) <= 470:
            break
        size -= 4
    lines = wrap(d, text, size, W - 130)[:9]
    y = 300
    for line in lines:
        draw_centered(d, W // 2, y, line, size, WHITE)
        y += size * 1.45
    f_small = ImageFont.truetype(str(FONT_LATIN), 24)
    d.text((W // 2, H - 140), "Tahsan Master Agent", font=f_small,
           fill=MUTED, anchor="ma")
    return img


def frame_at(base, t, scene_dur, global_t, total_dur, accent=ACCENT):
    from PIL import ImageDraw
    img = base.copy()
    d = ImageDraw.Draw(img)
    # accent sweep bar under card, grows through the scene
    p = min(1.0, t / max(scene_dur, 0.01))
    d.rounded_rectangle([48, H - 225, W - 48, H - 213], radius=6, fill=(40, 47, 80))
    # int coords: Pillow 10.2 rounded_rectangle rejects some float x1
    d.rounded_rectangle([48, H - 225, 48 + int(max(12, (W - 96) * p)), H - 213],
                        radius=6, fill=accent)
    # overall progress at very bottom
    gp = min(1.0, global_t / max(total_dur, 0.01))
    d.rectangle([0, H - 10, int(max(1, W * gp)), H], fill=accent)
    return img


# ---------- job ----------
def _set_status(folder, **kw):
    with _jobs_lock:
        cur = _jobs.get(folder.name, {})
        cur.update(kw)
        _jobs[folder.name] = cur
        status = dict(cur)
    try:
        vdir = folder / "video"; vdir.mkdir(exist_ok=True)
        (vdir / "status.json").write_text(
            json.dumps(status, ensure_ascii=False), encoding="utf-8")
    except OSError:
        pass
    return status


def get_status(folder):
    with _jobs_lock:
        if folder.name in _jobs:
            return dict(_jobs[folder.name])
    try:
        s = json.loads((folder / "video" / "status.json").read_text(encoding="utf-8"))
        if isinstance(s, dict):
            if s.get("state") == "rendering":
                s = {"state": "failed",
                     "error": "Server restart হওয়ায় render থেমে গেছে — আবার ভিডিও বানাও চাপো।"}
            return s
    except Exception:
        pass
    if (folder / "video" / "video.mp4").is_file():
        return {"state": "done", "progress": 100}
    return {"state": "none", "progress": 0}


def is_rendering(folder):
    return get_status(folder).get("state") == "rendering"


def start_render(folder, script_text, emotion=None, video_type=None, use_voice=True):
    ok, why = deps_ok()
    if not ok:
        return {"state": "failed", "error": why}
    scenes = script_to_scenes_with_emotion(script_text, emotion)
    if not scenes:
        return {"state": "failed", "error": "স্ক্রিপ্টে ভিডিও বানানোর মতো লেখা পাওয়া যায়নি।"}
    accent, emotion_label = EMOTION_STYLES.get(emotion, EMOTION_STYLES["energetic"])
    type_label = TYPE_LABELS.get(video_type, "")
    _set_status(folder, state="rendering", progress=2, error=None,
                voice_ok=None, clone_used=None, voice_providers=[],
                started_at=time.time(),
                emotion=emotion, emotion_label=emotion_label,
                video_type=video_type, video_type_label=type_label)
    threading.Thread(target=_render,
                     args=(folder, scenes, accent, emotion_label, type_label, use_voice),
                     daemon=True).start()
    return {"state": "rendering", "progress": 2}


def _render(folder, scenes, accent=ACCENT, emotion_label="", type_label="", use_voice=True):
    t0 = time.time()
    try:
        ffmpeg = ffmpeg_path()
        vdir = folder / "video"; vdir.mkdir(exist_ok=True)
        tmp = vdir / "tmp"; tmp.mkdir(exist_ok=True)

        # 1) voice per scene via voice_chain (honest fallback).
        # Clone attempted only on hook (first) + CTA (last) scenes:
        # free clone quota is tiny (~1 audio-min/day on HF).
        durations, wav_parts, voice_ok = [], [], True
        providers_used, clone_used, dead, sheet = [], False, set(), []
        for i, scene in enumerate(scenes):
            text = scene["text"]
            _set_status(folder, progress=5 + int(25 * i / len(scenes)))
            dur = max(2.8, min(9.0, len(text) / 13.0))  # fallback estimate
            wav = tmp / f"s{i}.wav"
            provider, is_clone = None, False
            try:
                if not use_voice:
                    raise ValueError("voice node নেই")
                skip = set(dead)
                if i not in (0, len(scenes) - 1):
                    skip.add("clone_hf")
                r = voice_chain.synth_chunk(
                    {"text": text, "emotion": scene["emotion"],
                     "pause_after": 0.25, "emphasis": []}, skip=skip)
                # circuit breaker: a provider that failed once (quota/
                # auth/network) is not retried for every scene
                for e in r["errors"]:
                    dead.add(e.split(":")[0])
                if not r["audio"]:
                    raise ValueError("all voice providers failed")
                raw = tmp / f"s{i}.audio"
                raw.write_bytes(r["audio"])
                real = mp3_to_wav(ffmpeg, raw, wav)
                dur = max(2.5, min(11.0, real + 0.45))
                provider, is_clone = r["provider"], r["is_clone"]
                if provider not in providers_used:
                    providers_used.append(provider)
                clone_used = clone_used or is_clone
            except Exception:
                voice_ok = False
                tone_wav(wav, dur)
            sheet.append({"text": text, "emotion": scene["emotion"],
                          "provider": provider, "is_clone": is_clone})
            durations.append(dur)
            wav_parts.append(wav)
        # generation sheet + SRT in project (honest record)
        try:
            vdir.mkdir(exist_ok=True)
            (folder / "voice").mkdir(exist_ok=True)
            gen = {"voice_ok": voice_ok, "clone_used": clone_used,
                   "providers_used": providers_used, "chunks": sheet,
                   "note": ("তোমার cloned voice ব্যবহার হয়েছে (hook/CTA)।" if clone_used
                            else "এটা cloned voice নয় — TTS voice ব্যবহার হয়েছে।")}
            (folder / "voice" / "generation.json").write_text(
                json.dumps(gen, ensure_ascii=False, indent=1), encoding="utf-8")
            chunks = [{"text": x["text"], "emotion": x["emotion"],
                       "pause_after": 0.25} for x in sheet]
            (folder / "voice" / "subtitles.srt").write_text(
                voice_chain.build_srt(chunks, durations), encoding="utf-8")
        except OSError:
            pass
        # cap total length
        total = sum(durations)
        if total > MAX_TOTAL_SEC:
            scale = MAX_TOTAL_SEC / total
            durations = [d * scale for d in durations]
            total = MAX_TOTAL_SEC
        padded = []
        for i, (wav, dur) in enumerate(zip(wav_parts, durations)):
            p = tmp / f"p{i}.wav"
            pad_wav(wav, p, dur)
            padded.append(p)
        audio = tmp / "audio.wav"
        concat_wavs(padded, audio)
        _set_status(folder, progress=32, voice_ok=voice_ok,
                    clone_used=clone_used, voice_providers=providers_used)

        # 2) frames -> ffmpeg (raw pipe, ultrafast)
        out = vdir / "video.mp4"
        cmd = [ffmpeg, "-y", "-v", "error",
               "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}",
               "-r", str(FPS), "-i", "-",
               "-i", str(audio),
               "-c:v", "libx264", "-preset", "ultrafast", "-crf", "28",
               "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "64k",
               "-shortest", "-movflags", "+faststart", str(out)]
        proc = subprocess.Popen(cmd, stdin=subprocess.PIPE,
                                stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        total_frames = int(total * FPS)
        done_frames = 0
        try:
            for i, (scene, dur) in enumerate(zip(scenes, durations)):
                text = scene["text"]
                base = scene_base(text, i, len(scenes), accent, emotion_label, type_label)
                n = max(1, int(dur * FPS))
                for f in range(n):
                    img = frame_at(base, f / FPS, dur,
                                   done_frames / FPS, total, accent)
                    proc.stdin.write(img.tobytes())
                    done_frames += 1
                    if done_frames % 20 == 0:
                        _set_status(folder, progress=32 + int(
                            63 * done_frames / max(total_frames, 1)))
            proc.stdin.close()
        except BrokenPipeError:
            pass
        err = proc.stderr.read().decode(errors="replace")[-500:]
        proc.wait(timeout=600)
        if proc.returncode != 0 or not out.is_file() or out.stat().st_size < 10000:
            raise RuntimeError("ffmpeg render ব্যর্থ: " + (err or "unknown"))
        for f in tmp.iterdir():
            try: f.unlink()
            except OSError: pass
        try: tmp.rmdir()
        except OSError: pass
        _set_status(folder, state="done", progress=100, voice_ok=voice_ok,
                    clone_used=clone_used, voice_providers=providers_used,
                    duration_sec=round(total, 1), scenes=len(scenes),
                    size_bytes=out.stat().st_size,
                    render_sec=round(time.time() - t0, 1),
                    note=("✅ ভিডিও তৈরি হয়েছে। Download করে রাখো — server restart হলে মুছে যাবে। "
                          "এটা কোথাও পোস্ট হয়নি; পোস্টের আগে Final OK লাগবে।"
                          + ((" 🎙️ তোমার cloned voice (hook/CTA) + " +
                              ", ".join(providers_used) + "।") if clone_used else
                             (" 🎙️ Voice: " + ", ".join(providers_used) +
                              " (এটা cloned voice নয়)।") if providers_used else "")
                          + ("" if voice_ok else
                             (" ⚠️ Voice node workflow-তে ছিল না — শুধু হালকা সুর আছে।" if not use_voice
                              else " ⚠️ সব voice provider ব্যর্থ — শুধু হালকা সুর আছে।"))))
    except Exception as e:
        _set_status(folder, state="failed", progress=0,
                    error=f"ভিডিও বানানো যায়নি: {type(e).__name__}: {str(e)[:200]}")
