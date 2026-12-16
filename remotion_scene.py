"""Remotion scene-JSON generation + validation for Master Agent.

Schema mirrors remotion-template/src/types.ts (VideoProps) and
INSTRUCTION.md gates: scene types hook|point|step|warning|cta,
title <=8 words, sub <=12 words, highlight <=3, allowed icons,
asset source required (free-license needs license+sourceUrl).
No keys here. AI text comes from app.py's provider router; when AI
is unavailable a deterministic fallback builds scenes from the script
so the manual route always works. Never fakes an AI result.
"""
import json, re

SCENE_TYPES = ("hook", "point", "step", "warning", "cta")
ICONS = ("play", "free", "check", "warn", "bell", "bolt", "gift", "clock",
         "phone", "camera", "battery", "chip", "star", "price", "shield",
         "speed", "cart", "heart", "thumb")
ASSET_TYPES = ("phone", "icon", "image", "chart", "logo")
ASSET_SOURCES = ("own", "generated", "free-license")
ASSET_ENTRIES = ("spring", "slide", "zoom", "glow")
VIDEO_TYPE_MAP = {"ai_tutorial": "tutorial", "news": "news",
                  "listicle": "listicle", "documentary": "other",
                  "phone_review": "phone-review", "advertising": "advertising"}
EMOTION_ACCENT = {"energetic": "#FFB300", "friendly": "#4ADE80",
                  "surprised": "#C084FC", "serious": "#F87171",
                  "happy_cta": "#38BDF8"}
MAX_SCENES = 12
MAX_TOTAL_SEC = 62.0


def _words(s):
    return [w for w in re.split(r"\s+", str(s or "").strip()) if w]


def _clip_words(s, n):
    return " ".join(_words(s)[:n])


def _clean_asset(a):
    if not isinstance(a, dict) or a.get("type") not in ASSET_TYPES:
        return None
    if a.get("source") not in ASSET_SOURCES:
        return None  # INSTRUCTION gate 13: no source proof -> drop asset
    if a["source"] == "free-license" and not (a.get("license") and a.get("sourceUrl")):
        return None
    out = {"type": a["type"], "source": a["source"]}
    if a.get("entry") in ASSET_ENTRIES:
        out["entry"] = a["entry"]
    if a.get("icon") in ICONS:
        out["icon"] = a["icon"]
    for k in ("src", "license", "sourceUrl", "screenText", "screenSub",
              "label", "alt"):
        if isinstance(a.get(k), str) and a[k].strip():
            out[k] = a[k].strip()[:300]
    if a["type"] == "chart" and isinstance(a.get("bars"), list):
        bars = []
        for b in a["bars"][:6]:
            if isinstance(b, dict) and isinstance(b.get("value"), (int, float)):
                bars.append({"label": str(b.get("label", ""))[:40],
                             "value": max(0, min(100, float(b["value"])))})
        if bars:
            out["bars"] = bars
    if not out.get("alt"):
        out["alt"] = "scene-এর লাইনের সাথে মিলিয়ে বেছে নেওয়া visual"
    return out


def validate_and_repair(obj, topic="", video_type=None, emotion=None):
    """Return (scene_json, errors). Repairs what INSTRUCTION allows
    (clip words, clamp seconds, drop bad icon/asset); reports the rest."""
    errors = []
    if not isinstance(obj, dict):
        return None, ["scene JSON object নয়"]
    raw_scenes = obj.get("scenes")
    if not isinstance(raw_scenes, list) or not raw_scenes:
        return None, ["scenes[] খালি"]
    scenes = []
    step_n = 0
    for i, s in enumerate(raw_scenes[:MAX_SCENES]):
        if not isinstance(s, dict):
            errors.append(f"scene {i+1}: object নয়, বাদ")
            continue
        stype = s.get("type") if s.get("type") in SCENE_TYPES else (
            "hook" if i == 0 else "point")
        title = _clip_words(s.get("title"), 8)
        if not title:
            errors.append(f"scene {i+1}: title নেই, বাদ")
            continue
        scene = {"type": stype, "title": title}
        sub = _clip_words(s.get("sub"), 12)
        if sub:
            scene["sub"] = sub
        kicker = _clip_words(s.get("kicker"), 4)
        if kicker:
            scene["kicker"] = kicker
        hl = [w for w in (s.get("highlight") or [])
              if isinstance(w, str) and w in title][:3]
        if hl:
            scene["highlight"] = hl
        if s.get("icon") in ICONS:
            scene["icon"] = s["icon"]
        if stype == "step":
            step_n += 1
            scene["step"] = step_n
        if stype == "cta":
            scene["button"] = _clip_words(s.get("button") or "Subscribe", 3)
        asset = _clean_asset(s.get("asset"))
        if asset:
            scene["asset"] = asset
        try:
            sec = float(s.get("seconds") or 4)
        except (TypeError, ValueError):
            sec = 4.0
        scene["seconds"] = round(max(2.0, min(8.0, sec)), 1)
        scenes.append(scene)
    if not scenes:
        return None, errors + ["কোনো valid scene নেই"]
    if scenes[0]["type"] != "hook":
        scenes[0]["type"] = "hook"
        scenes[0].pop("step", None)
    if scenes[-1]["type"] != "cta":
        scenes.append({"type": "cta", "title": "প্রম্পট পেতে কমেন্ট করুন",
                       "sub": "সেভ করুন, প্রতিদিন সহজ AI শিখুন",
                       "button": "Subscribe", "icon": "bell", "seconds": 4.0})
    total = sum(s["seconds"] for s in scenes)
    if total > MAX_TOTAL_SEC:
        scale = MAX_TOTAL_SEC / total
        for s in scenes:
            s["seconds"] = round(max(2.0, s["seconds"] * scale), 1)
    # subtitles: keep valid cues, else derive from scenes (INSTRUCTION §7)
    cues, t = [], 0.0
    raw_cues = obj.get("subtitles")
    if isinstance(raw_cues, list):
        for c in raw_cues[:40]:
            if (isinstance(c, dict) and isinstance(c.get("text"), str)
                    and c["text"].strip()
                    and isinstance(c.get("start"), (int, float))
                    and isinstance(c.get("end"), (int, float))
                    and c["end"] > c["start"] >= 0):
                cues.append({"start": round(float(c["start"]), 2),
                             "end": round(float(c["end"]), 2),
                             "text": c["text"].strip()[:160]})
    if not cues:
        for s in scenes:
            text = (s["title"] + (" — " + s["sub"] if s.get("sub") else ""))
            cues.append({"start": round(t, 2),
                         "end": round(t + s["seconds"], 2),
                         "text": text[:160]})
            t += s["seconds"]
    accent = obj.get("accent")
    if not (isinstance(accent, str) and re.fullmatch(r"#[0-9A-Fa-f]{6}", accent)):
        accent = EMOTION_ACCENT.get(emotion, "#7C4DFF")
    scene_json = {
        "topic": str(obj.get("topic") or topic or "AI ভিডিও")[:120],
        "videoType": VIDEO_TYPE_MAP.get(video_type, "tutorial"),
        "accent": accent, "fps": 30, "music": False, "sfx": False,
        "voice": None, "scenes": scenes, "subtitles": cues,
    }
    return scene_json, errors


def parse_ai_json(text):
    """Extract first JSON object from AI reply (fences tolerated)."""
    if not text:
        return None
    text = re.sub(r"```(?:json)?", "", text)
    start = text.find("{")
    if start < 0:
        return None
    depth = 0
    for i in range(start, len(text)):
        if text[i] == "{":
            depth += 1
        elif text[i] == "}":
            depth -= 1
            if depth == 0:
                try:
                    return json.loads(text[start:i + 1])
                except Exception:
                    return None
    return None


def scene_prompt(script, topic, video_type_label, emotion_label):
    return (
        "Convert this Bangla voiceover script into Remotion scene JSON. "
        "Reply with ONLY valid JSON, no markdown, matching exactly: "
        '{"topic":str,"accent":"#RRGGBB","fps":30,"music":false,"sfx":false,'
        '"voice":null,"scenes":[{"type":"hook|point|step|warning|cta",'
        '"kicker":str?,"title":str,"sub":str?,"highlight":[str],'
        '"icon":"play|free|check|warn|bell|bolt|gift|clock|phone",'
        '"step":int?,"button":str?,"seconds":number,'
        '"asset":{"type":"phone|icon|chart","source":"generated",'
        '"entry":"spring|slide|zoom|glow","icon":str?,"screenText":str?,'
        '"alt":str}?}],"subtitles":[{"start":number,"end":number,"text":str}]}. '
        "Hard rules: first scene hook (result/problem, no greeting), then "
        "point/promise, numbered steps zero-to-finish (where to get the free "
        "tool, what to click, where Bangla voice comes from), one warning "
        "scene with honest free limit, last scene cta with prompt-pack "
        "comment keyword + Subscribe. Title max 8 words, sub max 12 words, "
        "highlight max 3 words copied from title, 6-10 scenes, seconds "
        "3-6 each, total 35-55s. Subtitles = script lines timed to scene "
        "seconds. Assets: drawn phone mockup for phone/tutorial scenes, "
        "icon otherwise; never other people's images. "
        f"Video type: {video_type_label}. Emotion: {emotion_label}. "
        f"Topic: {topic}\nScript:\n{script[:4000]}")


def _clean_line(s):
    s = re.sub(r"\[.*?\]", "", s)
    s = re.sub(r"[*_`#>]", "", s)
    s = re.sub(r"^\s*[-•\d]+[.)]?\s*", "", s)
    return re.sub(r"\s+", " ", s).strip()


def fallback_scene_json(script, topic="", video_type=None, emotion=None):
    """Deterministic scenes from script lines when no AI is available."""
    lines = []
    for raw in (script or "").splitlines():
        line = _clean_line(raw)
        if len(line) < 4 or re.match(
                r"^(script|স্ক্রিপ্ট|voiceover|ভয়েস|scene|দৃশ্য)\s*[:：]?\s*$",
                line, re.I):
            continue
        for p in re.split(r"(?<=[।.!?])\s+", line):
            if len(p.strip()) >= 4:
                lines.append(p.strip()[:220])
    if not lines:
        lines = [topic or "ফ্রি AI দিয়ে ভিডিও বানান"]
    lines = lines[:9]
    icons = ["play", "free", "check", "bolt", "gift", "clock", "phone"]
    entries = ["spring", "slide", "zoom", "glow"]
    scenes, step_n = [], 0
    for i, line in enumerate(lines):
        words = _words(line)
        title = " ".join(words[:8])
        sub = " ".join(words[8:20])
        if i == 0:
            stype, kicker = "hook", "থামুন!"
        elif i == len(lines) - 1 and len(lines) > 2:
            stype, kicker = "cta", ""
        elif any(w in line for w in ("সীমা", "limit", "সতর্ক", "খরচ", "watermark")):
            stype, kicker = "warning", "সত্যি কথা"
        elif re.search(r"(চাপ|click|ক্লিক|খুল|যান|বসা|আপলোড|ডাউনলোড)", line):
            stype, kicker = "step", ""
            step_n += 1
        else:
            stype, kicker = "point", ""
        scene = {"type": stype, "title": title, "seconds": 4.5,
                 "icon": icons[i % len(icons)],
                 "asset": {"type": "phone" if video_type in
                           ("ai_tutorial", "phone_review") else "icon",
                           "source": "generated",
                           "entry": entries[i % len(entries)],
                           "icon": icons[i % len(icons)],
                           "screenText": title[:40],
                           "alt": "এই লাইনের বিষয় ফোনের স্ক্রিনে দেখানো হচ্ছে"}}
        if sub:
            scene["sub"] = sub
        if kicker:
            scene["kicker"] = kicker
        if stype == "step":
            scene["step"] = step_n
        if stype == "cta":
            scene["button"] = "Subscribe"
            scene["icon"] = "bell"
        hl = [w for w in words[:8] if w in ("AI", "ফ্রি", "Free", "ভিডিও", "MP4")]
        if hl:
            scene["highlight"] = hl[:3]
        scenes.append(scene)
    obj = {"topic": topic or lines[0][:60], "scenes": scenes}
    scene_json, _ = validate_and_repair(obj, topic, video_type, emotion)
    return scene_json
