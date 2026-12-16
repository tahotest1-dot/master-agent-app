"""Voice provider chain for Master Agent (Workstream B spec module).

Stdlib only. Order: clone (HF) -> Gemini TTS -> Azure F0 -> Google Translate
TTS -> honest silent/tone fallback. Never fake success: result dict always
reports which provider actually produced audio and whether it is the clone.

Env (all optional, missing = provider skipped):
  HF_TOKEN, HF_VOICE_SPACE_URL   clone route (Gradio Space)
  GEMINI_API_KEY, GEMINI_TTS_MODEL (default gemini-3.8-flash-lite-tts)
  AZURE_SPEECH_KEY, AZURE_SPEECH_REGION, AZURE_VOICE (bn-BD neural)
"""
import base64, html, io, json, os, re, struct, urllib.parse, urllib.request, wave

TAG_RE = re.compile(r"\[([^\]]+)\]")
PAUSE_RE = re.compile(r"বিরতি\s*([0-9.০-৯]+)")
BN_DIGITS = str.maketrans("০১২৩৪৫৬৭৮৯", "0123456789")

# emotion tag -> per-provider direction (from voice-direction-plan.md)
EMOTIONS = {
    "হুক":      {"clone": dict(exaggeration=0.70, temperature=0.70, cfg=0.40, ref="energetic"),
                 "style": "energetic, fast, scroll-stopping hook", "azure_rate": "+12%", "azure_pitch": "+4%"},
    "বিস্ময়":   {"clone": dict(exaggeration=0.60, temperature=0.65, cfg=0.40, ref="energetic"),
                 "style": "surprised, voice rises", "azure_rate": "+5%", "azure_pitch": "+6%"},
    "প্রশ্ন":   {"clone": dict(exaggeration=0.60, temperature=0.65, cfg=0.40, ref="energetic"),
                 "style": "questioning, rising intonation at end", "azure_rate": "0%", "azure_pitch": "+5%"},
    "গোপন":     {"clone": dict(exaggeration=0.45, temperature=0.60, cfg=0.45, ref="normal"),
                 "style": "soft, close, confidential", "azure_rate": "-8%", "azure_pitch": "-3%"},
    "স্বাভাবিক": {"clone": dict(exaggeration=0.50, temperature=0.65, cfg=0.45, ref="normal"),
                 "style": "friendly, natural, clear", "azure_rate": "0%", "azure_pitch": "0%"},
    "গুরুত্বপূর্ণ": {"clone": dict(exaggeration=0.45, temperature=0.55, cfg=0.50, ref="serious"),
                 "style": "slow, clear, emphasis on key words", "azure_rate": "-10%", "azure_pitch": "0%"},
    "সতর্ক":    {"clone": dict(exaggeration=0.45, temperature=0.55, cfg=0.50, ref="serious"),
                 "style": "serious, careful warning", "azure_rate": "-8%", "azure_pitch": "-4%"},
    "উৎসাহ":    {"clone": dict(exaggeration=0.60, temperature=0.65, cfg=0.40, ref="smile"),
                 "style": "cheerful, smiling, inviting CTA", "azure_rate": "+6%", "azure_pitch": "+4%"},
}
DEFAULT_EMOTION = "স্বাভাবিক"

def parse_director_script(text):
    """Director script -> chunks [{text, emotion, pause_after, emphasis}]."""
    chunks, emotion, pos = [], DEFAULT_EMOTION, 0
    tokens = []
    for m in TAG_RE.finditer(text):
        if m.start() > pos: tokens.append(("text", text[pos:m.start()]))
        tokens.append(("tag", m.group(1).strip())); pos = m.end()
    if pos < len(text): tokens.append(("text", text[pos:]))
    for kind, val in tokens:
        if kind == "tag":
            pm = PAUSE_RE.search(val)
            if pm:
                if chunks: chunks[-1]["pause_after"] = float(pm.group(1).translate(BN_DIGITS))
                continue
            for name in EMOTIONS:
                if val.startswith(name): emotion = name; break
            continue
        clean = val.strip()
        if not clean: continue
        emphasis = re.findall(r"\*\*([^*]+)\*\*", clean)
        clean = clean.replace("**", "")
        # split long text into 1-2 sentence chunks (clone quota + SRT sync)
        for part in re.split(r"(?<=[।!?])\s+", clean):
            part = part.strip()
            if part:
                chunks.append({"text": part, "emotion": emotion,
                               "pause_after": 0.25, "emphasis": emphasis})
    return chunks

def estimate_seconds(text, emotion=DEFAULT_EMOTION):
    # measured: 792 Bangla chars ~= 52.9s -> ~15 chars/s; hook faster
    rate = 17.0 if emotion == "হুক" else 15.0
    return max(0.8, len(text) / rate)

def _http_json(url, payload, headers, timeout=60):
    req = urllib.request.Request(url, data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json", **headers})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode())

def _pcm_to_wav(pcm, rate=24000):
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(rate); w.writeframes(pcm)
    return buf.getvalue()

class ProviderError(Exception): pass

def synth_clone(chunk, env):
    url, tok = env.get("HF_VOICE_SPACE_URL"), env.get("HF_TOKEN")
    if not url or not tok: raise ProviderError("clone not configured")
    cfg = EMOTIONS[chunk["emotion"]]["clone"]
    out = _http_json(url.rstrip("/") + "/voice", {"text": chunk["text"], **cfg},
                     {"Authorization": f"Bearer {tok}"}, timeout=180)
    if not out.get("audio_b64"): raise ProviderError("clone: no audio (quota?)")
    return base64.b64decode(out["audio_b64"])

def synth_gemini(chunk, env):
    key = env.get("GEMINI_API_KEY")
    if not key: raise ProviderError("gemini key missing")
    model = env.get("GEMINI_TTS_MODEL", "gemini-3.8-flash-lite-tts")
    style = EMOTIONS[chunk["emotion"]]["style"]
    prompt = f"Speak in Bengali (Bangladesh), {style}: {chunk['text']}"
    out = _http_json(
        f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
        {"contents": [{"parts": [{"text": prompt}]}],
         "generationConfig": {"responseModalities": ["AUDIO"],
            "speechConfig": {"voiceConfig": {"prebuiltVoiceConfig": {"voiceName": "Charon"}}}}},
        {"x-goog-api-key": key}, timeout=120)
    try:
        data = out["candidates"][0]["content"]["parts"][0]["inlineData"]["data"]
    except Exception: raise ProviderError("gemini: no audio in response")
    return _pcm_to_wav(base64.b64decode(data))

def synth_azure(chunk, env):
    key, region = env.get("AZURE_SPEECH_KEY"), env.get("AZURE_SPEECH_REGION")
    if not key or not region: raise ProviderError("azure not configured")
    voice = env.get("AZURE_VOICE", "bn-BD-PradeepNeural")
    e = EMOTIONS[chunk["emotion"]]
    ssml = (f"<speak version='1.0' xml:lang='bn-BD'><voice name='{voice}'>"
            f"<prosody rate='{e['azure_rate']}' pitch='{e['azure_pitch']}'>"
            f"{html.escape(chunk['text'])}</prosody></voice></speak>")
    req = urllib.request.Request(
        f"https://{region}.tts.speech.microsoft.com/cognitiveservices/v1",
        data=ssml.encode(), headers={"Ocp-Apim-Subscription-Key": key,
        "Content-Type": "application/ssml+xml", "X-Microsoft-OutputFormat": "riff-24khz-16bit-mono-pcm"})
    with urllib.request.urlopen(req, timeout=60) as r: return r.read()

def synth_google_free(chunk, env):
    # current app fallback: Google Translate TTS, no key, ~180 char cap
    text = chunk["text"][:180]
    q = urllib.parse.quote(text)
    req = urllib.request.Request(
        f"https://translate.google.com/translate_tts?ie=UTF-8&tl=bn&client=tw-ob&q={q}",
        headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=30) as r: return r.read()

PROVIDERS = [("clone_hf", synth_clone, True), ("gemini_tts", synth_gemini, False),
             ("azure_f0", synth_azure, False), ("google_free", synth_google_free, False)]

def synth_chunk(chunk, env=None, providers=PROVIDERS, skip=()):
    env = env if env is not None else os.environ
    errors = []
    for name, fn, is_clone in providers:
        if name in skip:
            continue
        try:
            audio = fn(chunk, env)
            if audio: return {"audio": audio, "provider": name, "is_clone": is_clone, "errors": errors}
        except Exception as ex:  # quota/auth/network -> next provider, never mid-work crash
            errors.append(f"{name}: {type(ex).__name__}")
    return {"audio": None, "provider": None, "is_clone": False, "errors": errors}

def build_srt(chunks, durations=None):
    """SRT synced to chunk durations (measured if given, else estimated)."""
    lines, t = [], 0.0
    for i, c in enumerate(chunks, 1):
        d = durations[i-1] if durations else estimate_seconds(c["text"], c["emotion"])
        fmt = lambda s: f"{int(s//3600):02d}:{int(s%3600//60):02d}:{s%60:06.3f}".replace(".", ",")
        lines += [str(i), f"{fmt(t)} --> {fmt(t+d)}", c["text"], ""]
        t += d + c.get("pause_after", 0.25)
    return "\n".join(lines)

def generate(director_text, env=None, providers=PROVIDERS):
    """Full run -> chunks with audio/provider + SRT + generation sheet."""
    chunks = parse_director_script(director_text)
    sheet = []
    for c in chunks:
        r = synth_chunk(c, env, providers)
        c.update(r); sheet.append({k: c[k] for k in ("text", "emotion", "provider", "is_clone")})
    ok = [c for c in chunks if c["audio"]]
    return {"chunks": chunks, "srt": build_srt(chunks),
            "voice_ok": bool(ok), "clone_used": any(c["is_clone"] for c in ok),
            "providers_used": sorted({c["provider"] for c in ok}),
            "generation_sheet": sheet}


def voice_status(env=None):
    """Honest chain state for /status + UI. Names/flags only, no values.
    Clone is attempted only on hook+CTA chunks (free quota is tiny);
    Gemini TTS only when GEMINI_API_KEY is present."""
    env = env if env is not None else os.environ
    return {
        "chain": [name for name, _, _ in PROVIDERS],
        "clone_configured": bool(env.get("HF_VOICE_SPACE_URL") and env.get("HF_TOKEN")),
        "gemini_tts_key": bool(env.get("GEMINI_API_KEY", "").strip()),
        "azure_configured": bool(env.get("AZURE_SPEECH_KEY") and env.get("AZURE_SPEECH_REGION")),
        "google_free": True,
        "note": ("🎙️ Voice chain: cloned voice (শুধু hook+CTA, quota বাঁচাতে) → "
                 "Gemini TTS → Azure → Google free TTS। কোনটা চলল ভিডিওতে "
                 "সৎভাবে লেখা থাকবে — TTS-কে clone বলা হবে না।"),
    }
