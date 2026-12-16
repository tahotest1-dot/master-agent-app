"""Tahsan Master Agent backend - stdlib only, no dependencies.
Run: python3 app.py  (PORT env, default 8000)
Keys come from environment variables only, never from code.
Optional owner lock: set OWNER_TOKEN env; then POST /master and
POST /settings need header X-Owner-Token with that value."""
import html as html_lib
import hmac, json, os, re, threading, time, urllib.request, urllib.error
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse, unquote, parse_qs
from zoneinfo import ZoneInfo
import video_render
import remotion_scene
import multi_ai
import voice_chain
import auth_google
import publish_youtube

BASE = Path(__file__).parent
ICONS = (BASE / "icons").resolve()
PROJECTS = BASE / "projects"; PROJECTS.mkdir(exist_ok=True)
SETTINGS_FILE = BASE / "settings.json"
TOPICS_FILE = BASE / "topics.json"
MEMBERS_FILE = BASE / "members.json"
KEYS_FILE = BASE / "provider_keys.json"  # owner-pasted keys, never returned
TZ = ZoneInfo("Asia/Dhaka")
MAX_BODY = 32 * 1024

# One legit key per provider (their own free tiers). Priority order:
PROVIDERS = [
    {"name":"gemini","env":"GEMINI_API_KEY","base":"https://generativelanguage.googleapis.com/v1beta/openai","model":os.getenv("GEMINI_MODEL","gemini-3.5-flash-lite")},
    {"name":"groq","env":"GROQ_API_KEY","base":"https://api.groq.com/openai/v1","model":os.getenv("GROQ_MODEL","llama-3.3-70b-versatile")},
    {"name":"openrouter","env":"OPENROUTER_API_KEY","base":"https://openrouter.ai/api/v1","model":os.getenv("OPENROUTER_MODEL","meta-llama/llama-3.3-70b-instruct:free")},
    {"name":"cerebras","env":"CEREBRAS_API_KEY","base":"https://api.cerebras.ai/v1","model":os.getenv("CEREBRAS_MODEL","llama-3.3-70b")},
    {"name":"mistral","env":"MISTRAL_API_KEY","base":"https://api.mistral.ai/v1","model":os.getenv("MISTRAL_MODEL","mistral-small-latest")},
    {"name":"zai","env":"ZAI_API_KEY","base":"https://api.z.ai/api/paas/v4","model":os.getenv("ZAI_MODEL","glm-4.7-flash")},
    # Cloudflare needs account id in URL: placeholder until CLOUDFLARE_ACCOUNT_ID env set
    {"name":"cloudflare","env":"CLOUDFLARE_API_KEY","base":"","model":os.getenv("CLOUDFLARE_MODEL","@cf/meta/llama-3.3-70b-instruct-fp8-fast"),"placeholder":True},
]
PROVIDER_LABELS = {"gemini":"Gemini","groq":"Groq","openrouter":"OpenRouter",
    "cerebras":"Cerebras","mistral":"Mistral","zai":"Z.AI GLM","cloudflare":"Cloudflare Workers AI"}
state = {"last_stage":"idle","last_run":None,"history":[]}
run_lock = threading.Lock()
settings_lock = threading.Lock()

# ---------- settings / schedule (env default, settings.json override) ----------
def _valid_time(v):
    m = re.fullmatch(r"([01]\d|2[0-3]):([0-5]\d)", str(v or "").strip())
    return m.group(0) if m else None

VIDEO_TYPES = {
 "ai_tutorial": ("AI টিউটোরিয়াল", "Zero-to-finish AI tutorial: where the free tool comes from, what to click, Bangla voice source, ready prompt pack."),
 "news": ("খবর/আপডেট", "AI news/update style: what changed, why it matters for beginners, what to try now, honest limits."),
 "listicle": ("লিস্ট/টপ-৫", "Listicle/top-5 style: numbered items, each with one clear benefit and free limit."),
 "documentary": ("ডকুমেন্টারি", "Documentary style: story arc, verified facts, calm narration, visual scene ideas per line."),
 "phone_review": ("ফোন রিভিউ", "Phone review style: design, display, camera, battery, price honesty, who should buy."),
 "advertising": ("বিজ্ঞাপন", "Advertising style: strong hook, problem-solution, clear offer/CTA, no false claims."),
}
EMOTIONS = {
 "energetic": ("উৎসাহী", "Energetic, fast, exciting delivery; strong hook words."),
 "friendly": ("বন্ধুসুলভ", "Friendly, warm, like talking to a friend; simple words."),
 "surprised": ("বিস্ময়", "Surprised/wonder tone; curiosity questions, reveal moments."),
 "serious": ("সিরিয়াস/সতর্ক", "Serious/warning tone; clear cautions, honest limits up front."),
 "happy_cta": ("হাসিখুশি CTA", "Smiling, happy tone; cheerful strong CTA at the end."),
}
NODE_IDS = ("topic","script","voice","video","remotion","packaging","final_ok","post")
STANDARD_CHAIN = list(NODE_IDS)
TRIGGER_TYPES = ("schedule","manual")  # gmail trigger NOT connected (honest, disabled in UI)

def _valid_chain(v):
    if not isinstance(v, list): return None
    chain = []
    for n in v:
        if n in NODE_IDS and n not in chain: chain.append(n)
    return chain or None

SECTION_IDS = ("guide","login","api","trending","workflow","master","schedule","projects")
def _valid_section_order(v):
    if not isinstance(v, list): return None
    order=[]
    for n in v:
        if n in SECTION_IDS and n not in order: order.append(n)
    return (order + [n for n in SECTION_IDS if n not in order]) if order else None

def _valid_provider_order(v):
    if not isinstance(v, list): return None
    names = [p["name"] for p in PROVIDERS]
    order = []
    for n in v:
        if n in names and n not in order: order.append(n)
    if not order: return None
    return order + [n for n in names if n not in order]

def load_settings():
    s = {"schedule_time": _valid_time(os.getenv("SCHEDULE_TIME")) or "09:00",
         "schedule_enabled": os.getenv("SCHEDULE_ENABLED","1").strip().lower() not in ("0","false","no","off"),
         "trigger_type": "schedule", "workflow_nodes": list(STANDARD_CHAIN),
         "video_type": "ai_tutorial", "emotion": "energetic",
         "provider_order": [p["name"] for p in PROVIDERS],
         "section_order": list(SECTION_IDS)}
    try:
        saved = json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
        if isinstance(saved, dict):
            if _valid_time(saved.get("schedule_time")): s["schedule_time"] = saved["schedule_time"]
            if isinstance(saved.get("schedule_enabled"), bool): s["schedule_enabled"] = saved["schedule_enabled"]
            if saved.get("trigger_type") in TRIGGER_TYPES: s["trigger_type"] = saved["trigger_type"]
            if _valid_chain(saved.get("workflow_nodes")): s["workflow_nodes"] = _valid_chain(saved["workflow_nodes"])
            if saved.get("video_type") in VIDEO_TYPES: s["video_type"] = saved["video_type"]
            if saved.get("emotion") in EMOTIONS: s["emotion"] = saved["emotion"]
            if _valid_provider_order(saved.get("provider_order")):
                s["provider_order"] = _valid_provider_order(saved["provider_order"])
            if _valid_section_order(saved.get("section_order")):
                s["section_order"] = _valid_section_order(saved["section_order"])
    except Exception:
        pass  # missing/corrupt settings file -> env defaults, never crash
    return s

def save_settings(s):
    with settings_lock:
        tmp = SETTINGS_FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps(s, ensure_ascii=False), encoding="utf-8")
        tmp.replace(SETTINGS_FILE)

def next_run(s=None):
    s = s or load_settings()
    if not s["schedule_enabled"] or s.get("trigger_type") != "schedule": return None
    hh, mm = map(int, s["schedule_time"].split(":"))
    now = datetime.now(TZ)
    nxt = now.replace(hour=hh, minute=mm, second=0, microsecond=0)
    if nxt <= now: nxt += timedelta(days=1)
    return nxt.isoformat()

# ---------- AI providers with seamless failover ----------
keys_lock = threading.Lock()
def load_saved_keys():
    try:
        d = json.loads(KEYS_FILE.read_text(encoding="utf-8"))
        if isinstance(d, dict):
            return {k: v for k, v in d.items()
                    if k in PROVIDER_LABELS and isinstance(v, str) and v.strip()}
    except Exception:
        pass
    return {}

def save_saved_keys(keys):
    with keys_lock:
        tmp = KEYS_FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps(keys), encoding="utf-8")
        try: tmp.chmod(0o600)
        except OSError: pass
        tmp.replace(KEYS_FILE)
        try: KEYS_FILE.chmod(0o600)
        except OSError: pass

def key_of(p):
    """Env key first (permanent), else owner-pasted saved key."""
    return os.getenv(p["env"],"").strip() or load_saved_keys().get(p["name"],"").strip()

def key_source(p):
    if os.getenv(p["env"],"").strip(): return "env"
    if load_saved_keys().get(p["name"],"").strip(): return "saved"
    return None

def provider_base(p):
    if p["name"] == "cloudflare":
        acct = os.getenv("CLOUDFLARE_ACCOUNT_ID","").strip()
        return f"https://api.cloudflare.com/client/v4/accounts/{acct}/ai/v1" if acct else ""
    return p["base"]

def ordered_providers():
    order = load_settings().get("provider_order") or [p["name"] for p in PROVIDERS]
    by = {p["name"]: p for p in PROVIDERS}
    return [by[n] for n in order if n in by]

def provider_status():
    out = []
    for i, p in enumerate(ordered_providers()):
        src = key_source(p); k = key_of(p)
        out.append({"name": p["name"], "label": PROVIDER_LABELS[p["name"]],
            "priority": i + 1, "key_set": bool(k), "key_source": src,
            "masked": ("••••" + k[-4:]) if k else None,
            "model": p["model"], "placeholder": bool(p.get("placeholder")) and not provider_base(p),
            "usable": bool(k and provider_base(p))})
    return out

def available():
    return [p for p in ordered_providers() if key_of(p) and provider_base(p)]

def call_provider(p, system, user, timeout=60):
    body = json.dumps({"model":p["model"],"messages":[
        {"role":"system","content":system},{"role":"user","content":user}]}).encode()
    req = urllib.request.Request(provider_base(p)+"/chat/completions", data=body,
        headers={"Content-Type":"application/json","Authorization":"Bearer "+key_of(p)})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        data = json.loads(r.read())
    text = data["choices"][0]["message"]["content"]
    if not isinstance(text, str) or not text.strip():
        raise ValueError("empty response")
    return text

def ai(system, user, exclude=()):
    """Try providers in order; on limit (429) / auth / network error,
    silently move to the next provider. Errors carry only name+code,
    never key or response body."""
    errors = []
    for p in available():
        if p["name"] in exclude: continue
        try:
            return {"provider":p["name"],"text":call_provider(p,system,user)}
        except urllib.error.HTTPError as e:
            errors.append(f'{p["name"]}: HTTP {e.code}')
        except Exception as e:
            errors.append(f'{p["name"]}: {type(e).__name__}')
    return {"provider":None,"text":None,"errors":errors}

def ai_mode():
    """Honest debate mode: multi only if >=2 providers actually keyed."""
    keyed = [p["name"] for p in available()]
    mode = "multi" if len(keyed) >= 2 else "single" if keyed else "none"
    note = ("🤖 Multi-AI debate চালু — " + ", ".join(keyed) +
            " একসাথে draft/critique/verify/judge করে।" if mode == "multi"
            else "⚠️ এখন একটাই AI (" + keyed[0] + ") — নিজে draft+যাচাই করে; "
                 "সত্যিকারের multi-AI debate-এর জন্য আরেকটা provider-এর "
                 "free key লাগবে (Groq/OpenRouter)।" if mode == "single"
            else "⚠️ কোনো AI key নেই — কাজ শুরু হবে না।")
    return {"mode": mode, "providers_keyed": keyed, "note": note}

def _provider_by_name(name):
    for p in PROVIDERS:
        if p["name"] == name:
            return p
    raise KeyError(name)

def load_topics():
    try:
        d = json.loads(TOPICS_FILE.read_text(encoding="utf-8"))
        if isinstance(d, dict):
            return d
    except Exception:
        pass
    return {"status": "never_refreshed", "ranked": [], "chosen": None,
            "signals": {}, "errors": [],
            "note": "এখনো trending টপিক খোঁজা হয়নি — 🔍 টপিক খোঁজো চাপো (owner)।"}

def refresh_topics():
    """Free signals (Trends BD RSS + YouTube search + channel RSS),
    then AI candidates scored by code. Every failure reported honestly."""
    signals = multi_ai.collect_signals()
    counts = {k: len(signals.get(k, [])) for k in ("trends", "youtube", "channels")}
    done = []
    for d in PROJECTS.iterdir():
        if d.is_dir():
            try:
                m = json.loads((d / "meta.json").read_text(encoding="utf-8"))
                if m.get("instruction"):
                    done.append(m["instruction"][:120])
            except Exception:
                pass
    result = {"at": datetime.now(TZ).isoformat(), "signals": counts,
              "signal_errors": signals.get("errors", []),
              "facebook_note": "Facebook Reels-এর free public API নেই — manual signal ছাড়া আসে না, ভুয়া দেখানো হয় না।",
              **ai_mode()}
    if not available():
        result.update(status="key_needed_for_candidates", ranked=[], chosen=None,
            note="Trending signal আনা হয়েছে, কিন্তু টপিক সাজাতে অন্তত একটা AI key লাগবে।")
    else:
        debate = multi_ai.Debate([p["name"] for p in available()],
            lambda name, system, user: call_provider(_provider_by_name(name), system, user))
        picked = multi_ai.pick_topic(debate, signals, done)
        result.update(status=picked["status"], ranked=picked.get("ranked", []),
                      chosen=picked.get("chosen"),
                      candidates_by=picked.get("candidates_by"),
                      errors=picked.get("errors", []),
                      note=picked.get("note") or
                           "✅ ২০+ স্কোর পাওয়া টপিক বেছে নেওয়া হয়েছে (প্রমাণসহ)।")
    try:
        TOPICS_FILE.write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
    except OSError:
        pass
    return result

MASTER_RULES = ("You work for Tahsan, Bengali AI-tutorial creator. Simple spoken Bangla, "
 "beginner-friendly, hook first 3 seconds, zero-to-finish steps, honest free limits, "
 "never copy others, end with CTA. Draft, then self-check: cut weak lines, add missing steps.")

STAGES = [
 ("topic_debate","Pick ONE trending Bengali AI-tutorial topic. Give topic, why now, competitor gap, score /100. Reject weak topics."),
 ("script_debate","Write the voiceover script: hook, promise, numbered steps, free-limit warning, prompt-pack giveaway, CTA. Short lines, emotion tag per line."),
 ("packaging","Give 3 title+thumbnail text pairs, description, hashtags, pinned comment. YouTube subscribe CTA."),
]

STAGE_NODE = {"topic_debate":"topic","script_debate":"script","packaging":"packaging"}

def run_master(instruction, video_type=None, emotion=None, trigger_type=None, workflow_nodes=None):
    s = load_settings()
    video_type = video_type if video_type in VIDEO_TYPES else s["video_type"]
    emotion = emotion if emotion in EMOTIONS else s["emotion"]
    trigger_type = trigger_type if trigger_type in TRIGGER_TYPES else s["trigger_type"]
    chain = _valid_chain(workflow_nodes) or s["workflow_nodes"]
    stages = [(n,t) for n,t in STAGES if STAGE_NODE[n] in chain]
    if not stages:
        return {"status":"no_stage_node",
                "message":"Workflow-তে টপিক/স্ক্রিপ্ট/টাইটেল node একটাও নেই — Agent দিয়ে সাজাও চাপো অথবা node যোগ করো।",
                "stages":[]}
    if not available():
        return {"status":"key_needed",
                "message":"কোনো API key সেট নেই। Hosting settings (Render Environment)-এ অন্তত একটা ফ্রি key বসাও (Gemini/Groq/OpenRouter/Cerebras/Mistral)। Key বসালে এখানেই কাজ শুরু হবে।",
                "stages":[]}
    if not run_lock.acquire(blocking=False):
        return {"status":"busy","message":"একটা কাজ ইতিমধ্যে চলছে। শেষ হলে আবার চেষ্টা করো।","stages":[]}
    try:
        slug = re.sub(r'[^a-z0-9]+','-',instruction.lower())[:40].strip('-') or "video"
        now = datetime.now(TZ)
        folder = PROJECTS / f'{now:%Y-%m-%d-%H%M%S}-{slug}'
        n = 2
        while folder.exists():
            folder = PROJECTS / f'{now:%Y-%m-%d-%H%M%S}-{slug}-{n}'; n += 1
        for sub in ("script","voice","video","thumbnail"):
            (folder/sub).mkdir(parents=True, exist_ok=True)
        meta = {"video_type":video_type,"video_type_label":VIDEO_TYPES[video_type][0],
                "emotion":emotion,"emotion_label":EMOTIONS[emotion][0],
                "trigger_type":trigger_type,"workflow_nodes":chain,
                "instruction":instruction[:500],"created_at":now.isoformat(),
                "ai_mode":ai_mode()["mode"],
                "providers_keyed":ai_mode()["providers_keyed"]}
        try:
            (folder/"meta.json").write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")
        except OSError:
            pass
        style = (f"Video type: {VIDEO_TYPES[video_type][0]} — {VIDEO_TYPES[video_type][1]} "
                 f"Emotion/tone: {EMOTIONS[emotion][0]} — {EMOTIONS[emotion][1]} "
                 f"Write every line in this type and emotion.")
        results = []; context = instruction + "\n" + style
        chosen = load_topics().get("chosen")
        if chosen and "topic" in chain:
            context += ("\nTrending topic already scored by topic system "
                        f"({chosen.get('total')}/30, evidence-based): "
                        f"{chosen.get('topic','')} — verify, do not copy others.")
        debate = None
        if len(available()) >= 2:
            debate = multi_ai.Debate([p["name"] for p in available()],
                lambda n, system, user: call_provider(_provider_by_name(n), system, user))
        for name, task in stages:
            state["last_stage"] = name
            if debate is not None:
                # True multi-AI: draft -> critique -> verify -> judge,
                # roles rotate across providers with failover.
                r = debate.run_stage(name, task, context)
                if not r.get("output"):
                    results.append({"stage":name,"status":"all_providers_failed",
                                    "errors":r.get("errors",[]),"mode":r.get("mode")})
                    break
                final = r["output"]
                entry = {"stage":name,"status":"done","mode":r["mode"],
                         "draft_by":r.get("draft_by"),"critique_by":r.get("critique_by"),
                         "verify_by":r.get("verify_by"),"judge_by":r.get("judge_by"),
                         "output":final}
            else:
                # Single AI: draft + self-critique, labelled honestly.
                draft = ai(MASTER_RULES, f"Instruction: {context}\nStage: {name}. {task}")
                if not draft["text"]:
                    results.append({"stage":name,"status":"all_providers_failed",
                                    "errors":draft.get("errors",[]),"mode":"single"})
                    break
                critique = ai(MASTER_RULES,
                    f"Critique and improve this {name} output. Fix weak parts, keep best:\n{draft['text']}",
                    exclude=(draft["provider"],))
                final = critique["text"] or draft["text"]
                entry = {"stage":name,"status":"done","mode":"single",
                         "draft_by":draft["provider"],
                         "critique_by":critique["provider"],"output":final}
            try:
                (folder/"script"/f"{name}.md").write_text(final, encoding="utf-8")
            except OSError:
                pass  # read-only/ephemeral FS must not kill the run
            results.append(entry)
            context += f"\n\n[{name}]\n{final[:2000]}"
        # Packaging stage also makes caption + thumbnail PNG + manifest
        if "packaging" in chain:
            try:
                make_packaging(folder)
            except Exception:
                pass  # packaging files must not kill the run; endpoint can retry
        state.update(last_stage="awaiting_final_ok", last_run=datetime.now(TZ).isoformat())
        state["history"] = (state["history"] + [
            {"instruction":instruction[:200],"project":folder.name,"at":state["last_run"]}])[-20:]
        return {"status":"awaiting_final_ok","project":folder.name,"stages":results,
                "meta":meta,"ai_mode":ai_mode(),
                "note":"Final OK ছাড়া কিছু পোস্ট হবে না।"}
    except Exception:
        state["last_stage"] = "error"
        return {"status":"error","message":"কাজের মাঝে সমস্যা হয়েছে। একটু পরে আবার চেষ্টা করো।","stages":[]}
    finally:
        run_lock.release()

def scheduler():
    """Daily auto-run at settings time (default 09:00 Asia/Dhaka)."""
    last_auto_date = None
    while True:
        try:
            s = load_settings()
            now = datetime.now(TZ)
            if (s["schedule_enabled"] and s.get("trigger_type") == "schedule"
                    and now.strftime("%H:%M") == s["schedule_time"]
                    and last_auto_date != now.date()):
                last_auto_date = now.date()
                run_master("আজকের ট্রেন্ডিং বাংলা AI টিউটোরিয়াল টপিক বেছে পুরো প্যাকেজ তৈরি করো",
                           trigger_type="schedule")
        except Exception:
            pass  # scheduler must never die
        time.sleep(20)

# ---------- Packaging / publish (honest, Final OK gate) ----------
def _first_title(folder):
    f = folder / "script" / "packaging.md"
    if f.is_file():
        for line in f.read_text(encoding="utf-8", errors="replace").splitlines():
            t = re.sub(r"[*_`#>|\[\]]", "", line).strip(" -0123456789.)")
            t = re.sub(r"^(title|টাইটেল|thumbnail|থাম্বনেইল)\s*[:：]\s*", "", t, flags=re.I)
            if len(t) >= 8:
                return t[:100]
    script, meta = _project_script_meta(folder)
    return (meta.get("instruction") or "ফ্রি AI টুল বাংলা টিউটোরিয়াল")[:100]

def make_packaging(folder):
    """Caption + thumbnail PNG + manifest.json in the project.
    Manifest status follows decision.json; publish gate re-checks it."""
    script, meta = _project_script_meta(folder)
    title = _first_title(folder)
    summary = re.sub(r"\s+", " ", re.sub(r"[*_`#>|\[\]]", "", script))[:300]
    caption = publish_youtube.build_caption(title, summary or title)
    thumb = folder / "thumbnail" / "thumbnail.png"
    thumb_text = " ".join(title.split()[:4])
    publish_youtube.make_thumbnail(
        {"thumbnail_text": thumb_text, "badge": "FREE"}, thumb)
    decision = None
    try:
        d = json.loads((folder / "decision.json").read_text(encoding="utf-8"))
        if d.get("decision") in ("approved", "rejected"):
            decision = d["decision"]
    except Exception:
        pass
    manifest = {
        "video_short": "video/video.mp4" if (folder / "video" / "video.mp4").is_file() else "",
        "video_long": "",
        "title": caption["title"], "description": caption["description"],
        "tags": caption["tags"], "thumbnail": "thumbnail/thumbnail.png",
        "script": "script/script_debate.md",
        "publish_time": publish_youtube.next_slot("short").isoformat(),
        "status": "approved" if decision == "approved" else "waiting_ok",
        "note": "Long video এখনো app বানায় না — শুধু Short আছে, ভুয়া long দেখানো হয় না।",
    }
    (folder / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8")
    (folder / "thumbnail" / "caption.json").write_text(
        json.dumps(caption, ensure_ascii=False, indent=1), encoding="utf-8")
    return {"caption": caption, "thumbnail_ready": thumb.is_file(),
            "manifest": manifest, **publish_youtube.yt_status()}

def packaging_status(folder):
    caption = None
    try:
        caption = json.loads((folder / "thumbnail" / "caption.json")
                             .read_text(encoding="utf-8"))
    except Exception:
        pass
    manifest_status = None
    try:
        manifest_status = json.loads((folder / "manifest.json")
                                     .read_text(encoding="utf-8")).get("status")
    except Exception:
        pass
    return {"caption": caption,
            "thumbnail_ready": (folder / "thumbnail" / "thumbnail.png").is_file(),
            "manifest_status": manifest_status,
            "publish": publish_youtube.yt_status()}

# ---------- Remotion (GitHub Actions free render) ----------
GH_REPO = os.getenv("GITHUB_REPO", "tahotest1-dot/master-agent-app").strip()

def remotion_status(folder=None):
    st = {"token_set": bool(os.getenv("GITHUB_TOKEN", "").strip()),
          "repo": GH_REPO, "scene_ready": False, "render_state": "none",
          "actions_url": f"https://github.com/{GH_REPO}/actions/workflows/render-video.yml"}
    if folder is not None:
        st["scene_ready"] = (folder / "video" / "scene.json").is_file()
        try:
            r = json.loads((folder / "video" / "remotion.json").read_text(encoding="utf-8"))
            if isinstance(r, dict):
                st.update({k: r.get(k) for k in
                           ("render_state", "render_note", "scene_source",
                            "scene_count", "total_seconds") if r.get(k) is not None})
        except Exception:
            pass
    if not st["token_set"]:
        st["note"] = ("🔒 GitHub token যুক্ত নেই — auto render বন্ধ। Manual: scene JSON "
                      "download করে GitHub Actions-এ Render Remotion video চালাও, "
                      "অথবা Render Environment-এ GITHUB_TOKEN বসাও।")
    return st

def _project_script_meta(folder):
    script = ""
    for name in ("script_debate", "topic_debate"):
        f = folder / "script" / f"{name}.md"
        if f.is_file():
            script = f.read_text(encoding="utf-8", errors="replace")
            if name == "script_debate":
                break
    meta = {}
    try:
        m = json.loads((folder / "meta.json").read_text(encoding="utf-8"))
        if isinstance(m, dict):
            meta = m
    except Exception:
        pass
    return script, meta

def make_scene_json(folder):
    """AI (Gemini/router) scene JSON, deterministic fallback. Saves
    video/scene.json. Returns (scene_json, source, errors)."""
    script, meta = _project_script_meta(folder)
    if not script.strip():
        return None, None, ["স্ক্রিপ্ট নেই — আগে Workflow চালিয়ে স্ক্রিপ্ট বানাও"]
    topic = meta.get("instruction", "")[:80]
    scene_json, source, errors = None, "fallback", []
    if available():
        reply = ai(MASTER_RULES, remotion_scene.scene_prompt(
            script, topic, meta.get("video_type_label", "AI টিউটোরিয়াল"),
            meta.get("emotion_label", "উৎসাহী")))
        parsed = remotion_scene.parse_ai_json(reply.get("text"))
        if parsed:
            scene_json, errors = remotion_scene.validate_and_repair(
                parsed, topic, meta.get("video_type"), meta.get("emotion"))
            if scene_json:
                source = reply.get("provider") or "ai"
    if scene_json is None:
        scene_json = remotion_scene.fallback_scene_json(
            script, topic, meta.get("video_type"), meta.get("emotion"))
        source = "fallback"
    if scene_json is None:
        return None, None, errors or ["scene JSON বানানো যায়নি"]
    (folder / "video").mkdir(parents=True, exist_ok=True)
    (folder / "video" / "scene.json").write_text(
        json.dumps(scene_json, ensure_ascii=False, indent=1), encoding="utf-8")
    record = {"scene_source": source, "scene_count": len(scene_json["scenes"]),
              "total_seconds": round(sum(x["seconds"] for x in scene_json["scenes"]), 1),
              "render_state": "scene_ready",
              "render_note": "Scene JSON তৈরি। এবার Remotion render চালাও।"}
    try:
        (folder / "video" / "remotion.json").write_text(
            json.dumps(record, ensure_ascii=False), encoding="utf-8")
    except OSError:
        pass
    return scene_json, source, errors

def trigger_remotion_render(folder, composition="Short"):
    """repository_dispatch to GitHub Actions. Token env only; honest
    disabled result when missing. Never logs/returns the token."""
    token = os.getenv("GITHUB_TOKEN", "").strip()
    scene_file = folder / "video" / "scene.json"
    if not scene_file.is_file():
        scene_json, source, errors = make_scene_json(folder)
        if scene_json is None:
            return 400, {"error": "⚠️ " + "; ".join(errors)}
    else:
        scene_json = json.loads(scene_file.read_text(encoding="utf-8"))
    if not token:
        return 409, {"status": "manual_needed", **remotion_status(folder),
                     "message": ("🔒 GitHub token যুক্ত নেই বলে auto render শুরু হয়নি। "
                                 "Scene JSON তৈরি আছে — download করে GitHub Actions-এ "
                                 "manual চালাও, অথবা GITHUB_TOKEN বসাও।")}
    body = json.dumps({"event_type": "render-video", "client_payload": {
        "project": folder.name, "composition": composition,
        "scene": scene_json}}).encode()
    req = urllib.request.Request(
        f"https://api.github.com/repos/{GH_REPO}/dispatches", data=body,
        headers={"Content-Type": "application/json",
                 "Authorization": "Bearer " + token,
                 "Accept": "application/vnd.github+json",
                 "X-GitHub-Api-Version": "2022-11-28"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            code = r.status
    except urllib.error.HTTPError as e:
        return 502, {"error": f"GitHub render শুরু হয়নি (HTTP {e.code}) — token-এর "
                              "permission (Actions: write) যাচাই করো।"}
    except Exception as e:
        return 502, {"error": f"GitHub-এ পৌঁছানো যায়নি ({type(e).__name__}) — আবার চেষ্টা করো।"}
    record = {"render_state": "dispatched",
              "render_note": "GitHub Actions-এ render চলছে — শেষ হলে Actions পেজ থেকে MP4 artifact download করো।"}
    try:
        old = {}
        try:
            old = json.loads((folder / "video" / "remotion.json").read_text(encoding="utf-8"))
        except Exception:
            pass
        old.update(record)
        (folder / "video" / "remotion.json").write_text(
            json.dumps(old, ensure_ascii=False), encoding="utf-8")
    except OSError:
        pass
    return 200, {"ok": True, "github_status": code, **remotion_status(folder),
                 "message": record["render_note"]}

# ---------- HTTP ----------
STATIC = {"/manifest.json": ("manifest.json","application/manifest+json; charset=utf-8"),
          "/sw.js": ("sw.js","application/javascript; charset=utf-8")}
ICON_RE = re.compile(r"^/icons/[a-z0-9][a-z0-9-]*\.png$")
CSP = ("default-src 'self'; script-src 'self' 'unsafe-inline'; "
       "style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
       "connect-src 'self'; base-uri 'none'; frame-ancestors 'none'")

PROJECT_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,120}$")
STAGE_TITLES = {"topic_debate":"🎯 টপিক","script_debate":"📝 স্ক্রিপ্ট","packaging":"📦 টাইটেল / থাম্বনেইল / ডেসক্রিপশন"}

def project_folder(name):
    if not PROJECT_RE.match(name or ""): return None
    folder = (PROJECTS / name).resolve()
    if folder.parent != PROJECTS.resolve() or not folder.is_dir(): return None
    return folder

def project_detail(name):
    folder = project_folder(name)
    if folder is None: return None
    stages = []
    script_dir = folder / "script"
    if script_dir.is_dir():
        order = {name:i for i,(name,_) in enumerate(STAGES)}
        for f in sorted(script_dir.glob("*.md"), key=lambda f:(order.get(f.stem,99),f.stem)):
            try: text = f.read_text(encoding="utf-8", errors="replace")[:200000]
            except OSError: continue
            stages.append({"stage":f.stem,"title":STAGE_TITLES.get(f.stem,f.stem),"output":text})
    decision = None
    try:
        d = json.loads((folder/"decision.json").read_text(encoding="utf-8"))
        if isinstance(d, dict) and d.get("decision") in ("approved","rejected"): decision = d
    except Exception:
        pass
    meta = None
    try:
        m = json.loads((folder/"meta.json").read_text(encoding="utf-8"))
        if isinstance(m, dict): meta = m
    except Exception:
        pass
    return {"project":folder.name,"stages":stages,"decision":decision,"meta":meta,
            "video":video_render.get_status(folder),
            "remotion":remotion_status(folder),
            "packaging":packaging_status(folder),
            "status":decision["decision"] if decision else "awaiting_final_ok"}

def owner_ok(headers):
    token = os.getenv("OWNER_TOKEN","").strip()
    if not token: return True  # lock not configured yet (dashboard warns)
    return hmac.compare_digest(headers.get("X-Owner-Token",""), token)

def require(headers, permission):
    """authorize() on POSTs. Open only when neither owner token nor
    Google OAuth is configured (legacy lock-off state, UI warns).
    Otherwise session cookie (owner/member) or owner-token fallback."""
    if not os.getenv("OWNER_TOKEN","").strip() and not auth_google.oauth_configured():
        return True, {"email": "open-no-lock", "name": "Lock বন্ধ"}
    members = auth_google.load_members(str(MEMBERS_FILE))
    return auth_google.authorize(headers, permission, members)

def require_owner(headers):
    """Key save/delete/reorder: owner token match or owner Google session.
    If neither lock nor OAuth configured, refuse (never open key entry)."""
    token = os.getenv("OWNER_TOKEN","").strip()
    if token and hmac.compare_digest(headers.get("X-Owner-Token",""), token):
        return True
    if auth_google.oauth_configured():
        members = auth_google.load_members(str(MEMBERS_FILE))
        allowed, who = auth_google.authorize(headers, "manage_members", members)
        if allowed and who and auth_google.role_of(who.get("email",""), members) == "owner":
            return True
    return False

def auth_status():
    return {"oauth_configured": auth_google.oauth_configured(),
            "owner_emails_set": bool(auth_google.owner_emails()),
            "owner_token_fallback": bool(os.getenv("OWNER_TOKEN","").strip()),
            "note": ("Google login চালু আছে।" if auth_google.oauth_configured()
                     else "🔒 Google login এখনো connect হয়নি — owner token দিয়ে কাজ চলবে। "
                          "চালু করতে Render Environment-এ GOOGLE_CLIENT_ID, "
                          "GOOGLE_CLIENT_SECRET, OWNER_EMAILS, SESSION_SECRET বসাতে হবে।")}

class H(BaseHTTPRequestHandler):
    server_version = "MasterAgent/2.0"
    def log_message(self,*a): pass

    def _headers(self, code, ctype, length, cache="no-cache", extra=None):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(length))
        self.send_header("Cache-Control", cache)
        self.send_header("X-Content-Type-Options","nosniff")
        self.send_header("X-Frame-Options","DENY")
        self.send_header("Referrer-Policy","no-referrer")
        self.send_header("Content-Security-Policy", CSP)
        for k, v in (extra or {}).items(): self.send_header(k, v)
        self.end_headers()

    def send_bytes(self, b, ctype, code=200, cache="no-cache", head=False, extra=None):
        try:
            self._headers(code, ctype, len(b), cache, extra)
            if not head: self.wfile.write(b)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def send_json(self, obj, code=200, head=False):
        self.send_bytes(json.dumps(obj, ensure_ascii=False).encode(),
                        "application/json; charset=utf-8", code, head=head)

    def not_found(self, head=False):
        self.send_json({"error":"পাওয়া যায়নি (not found)"}, 404, head=head)

    def send_html(self, text, code=200, head=False, extra=None):
        self.send_bytes(text.encode(), "text/html; charset=utf-8", code,
                        head=head, extra=extra)

    def redirect(self, location, extra=None):
        try:
            self._headers(302, "text/html; charset=utf-8", 0,
                          extra={"Location": location, **(extra or {})})
        except (BrokenPipeError, ConnectionResetError):
            pass

    def identity(self):
        members = auth_google.load_members(str(MEMBERS_FILE))
        allowed, who = auth_google.authorize(self.headers, "view_projects", members)
        if not who:
            return {"logged_in": False, "role": "guest", "permissions": []}
        email = who.get("email", "")
        role = "owner" if email == "owner-token" else auth_google.role_of(email, members)
        perms = [perm for perm in auth_google.PERMISSIONS
                 if role == "owner" or auth_google.can(email, perm, members)]
        return {"logged_in": True, "email": email, "name": who.get("name", ""),
                "role": role, "permissions": perms}

    def do_GET(self, head=False):
        path = unquote(urlparse(self.path).path)
        try:
            if path in ("/","/index.html"):
                self.send_bytes((BASE/"dashboard.html").read_bytes(),
                                "text/html; charset=utf-8", head=head)
            elif path in STATIC:
                name, ctype = STATIC[path]
                extra = {"Service-Worker-Allowed":"/"} if path == "/sw.js" else None
                self.send_bytes((BASE/name).read_bytes(), ctype, head=head, extra=extra)
            elif ICON_RE.match(path):
                f = (BASE / path.lstrip("/")).resolve()
                if f.parent != ICONS or not f.is_file():
                    return self.not_found(head)
                self.send_bytes(f.read_bytes(), "image/png",
                                cache="public, max-age=86400", head=head)
            elif path == "/health":
                self.send_json({"ok":True,"time":datetime.now(TZ).isoformat()}, head=head)
            elif path == "/status":
                s = load_settings()
                self.send_json({
                    "providers":provider_status(),
                    "provider_note":"AI card drag করে আগে-পরে সাজাও — উপরেরটা আগে চলবে, লিমিট শেষ হলে পরেরটা। Key এখানে paste করে সেভ করা যায় (owner token লাগবে); ⚠️ server restart/redeploy হলে paste করা key মুছে যেতে পারে — স্থায়ী করতে Render Environment-এ বসাও।",
                    "any_key": bool(available()),
                    "owner_lock": bool(os.getenv("OWNER_TOKEN","").strip()),
                    "stage":state["last_stage"],"last_run":state["last_run"],
                    "schedule":s,"next_daily_run":next_run(s),
                    "ai_mode":ai_mode(),
                    "auth":auth_status(),
                    "voice":voice_chain.voice_status(),
                    "publish":publish_youtube.yt_status(),
                    "topics":{"status":load_topics().get("status"),
                              "chosen":(load_topics().get("chosen") or {}).get("topic")},
                    "remotion":remotion_status(),
                    "projects":sorted(d.name for d in PROJECTS.iterdir() if d.is_dir())}, head=head)
            elif path == "/topics":
                self.send_json(load_topics(), head=head)
            elif path == "/auth/me":
                self.send_json({**auth_status(), "identity": self.identity()}, head=head)
            elif path == "/auth/login":
                if not auth_google.oauth_configured():
                    self.send_html("<h2>🔒 Google login এখনো connect হয়নি</h2>"
                        "<p>Owner token দিয়ে কাজ চলবে। Google login চালু করতে "
                        "Render Environment-এ GOOGLE_CLIENT_ID, GOOGLE_CLIENT_SECRET, "
                        "OWNER_EMAILS, SESSION_SECRET বসাতে হবে।</p>"
                        "<p><a href='/'>← Dashboard-এ ফিরে যাও</a></p>", 409, head=head)
                else:
                    url, st = auth_google.login_url()
                    self.redirect(url, {"Set-Cookie":
                        f"ma_oauth_state={st}; Path=/; Max-Age=600; HttpOnly; Secure; SameSite=Lax"})
            elif path == "/auth/callback":
                q = parse_qs(urlparse(self.path).query)
                code = (q.get("code") or [""])[0]
                st = (q.get("state") or [""])[0]
                cookie_state = ""
                for part in self.headers.get("Cookie", "").split(";"):
                    if part.strip().startswith("ma_oauth_state="):
                        cookie_state = part.strip()[len("ma_oauth_state="):]
                claims = None
                if code and st and cookie_state and hmac.compare_digest(st, cookie_state):
                    try:
                        tokens = auth_google.exchange_code(code)
                        claims = auth_google.verify_id_token(tokens.get("id_token", ""))
                    except Exception:
                        claims = None
                if not claims or not claims.get("email"):
                    self.send_html("<h2>⚠️ Google login হয়নি</h2><p>আবার চেষ্টা করো।</p>"
                        "<p><a href='/'>← Dashboard</a></p>", 400, head=head)
                else:
                    sess = auth_google.make_session(claims["email"],
                                                    claims.get("name", ""))
                    self.redirect("/", {"Set-Cookie": auth_google.session_cookie(sess)})
            elif path == "/auth/logout":
                self.redirect("/", {"Set-Cookie":
                    "ma_session=; Path=/; Max-Age=0; HttpOnly; Secure; SameSite=Lax"})
            elif path == "/owner":
                ident = self.identity()
                if not auth_google.oauth_configured():
                    body = ("<h2>👑 Owner page</h2><p>🔒 Google login এখনো connect হয়নি — "
                            "তাই owner Gmail দিয়ে চেনা যাচ্ছে না। এখন owner token-ই "
                            "একমাত্র চাবি। চালু করতে Render Environment-এ "
                            "GOOGLE_CLIENT_ID, GOOGLE_CLIENT_SECRET, OWNER_EMAILS, "
                            "SESSION_SECRET বসাও।</p>")
                    code = 200
                elif ident.get("role") != "owner":
                    body = ("<h2>👑 Owner page</h2><p>⛔ এই পেজ শুধু owner-এর জন্য। "
                            "Owner Gmail দিয়ে <a href='/auth/login'>Google login</a> করো।</p>")
                    code = 403
                else:
                    members = auth_google.load_members(str(MEMBERS_FILE))
                    rows = "".join(
                        f"<li>{html_lib.escape(e)} — "
                        f"{html_lib.escape(', '.join(v.get('permissions', [])))}</li>"
                        for e, v in members.items()) or "<li>এখনো কোনো member নেই</li>"
                    keys = "".join(f"<li>{p['name']}: {'✅' if key_of(p) else '❌'}</li>"
                                   for p in PROVIDERS)
                    body = (f"<h2>👑 Owner page</h2>"
                            f"<p>Login: <b>{html_lib.escape(ident['email'])}</b> (owner)</p>"
                            f"<h3>Member permission</h3><ul>{rows}</ul>"
                            "<p>Member যোগ/বাদ dashboard থেকে owner token/session দিয়ে হয় "
                            "(POST /owner/members)। ⚠️ Render free-তে members.json "
                            "redeploy-এ মুছে যেতে পারে; owner env-এ থাকে বলে lock-out হবে না।</p>"
                            f"<h3>API key</h3><ul>{keys}</ul>"
                            f"<p>{html_lib.escape(ai_mode()['note'])}</p>")
                    code = 200
                self.send_html("<meta name='viewport' content='width=device-width,initial-scale=1'>"
                    "<body style='font-family:sans-serif;background:#0f1220;color:#eee;"
                    "max-width:700px;margin:auto;padding:16px;line-height:1.55'>"
                    + body + "<p><a href='/' style='color:#ffb300'>← Dashboard</a></p></body>",
                    code, head=head)
            elif re.fullmatch(r"/projects/([^/]+)/thumbnail\.png", path):
                folder = project_folder(path.split("/")[2])
                f = folder / "thumbnail" / "thumbnail.png" if folder else None
                if f is None or not f.is_file(): return self.not_found(head)
                self.send_bytes(f.read_bytes(), "image/png", head=head)
            elif path == "/settings":
                s = load_settings()
                self.send_json({"schedule":s,"next_daily_run":next_run(s)}, head=head)
            elif re.fullmatch(r"/projects/([^/]+)/video/status", path):
                folder = project_folder(path.split("/")[2])
                if folder is None: return self.not_found(head)
                self.send_json(video_render.get_status(folder), head=head)
            elif re.fullmatch(r"/projects/([^/]+)/video\.mp4", path):
                folder = project_folder(path.split("/")[2])
                f = folder / "video" / "video.mp4" if folder else None
                if f is None or not f.is_file(): return self.not_found(head)
                self.send_video(f, head)
            elif re.fullmatch(r"/projects/([^/]+)/scene\.json", path):
                folder = project_folder(path.split("/")[2])
                f = folder / "video" / "scene.json" if folder else None
                if f is None or not f.is_file(): return self.not_found(head)
                self.send_bytes(f.read_bytes(), "application/json; charset=utf-8",
                                head=head, extra={"Content-Disposition":
                                f'attachment; filename="{folder.name}-scene.json"'})
            elif path.startswith("/projects/"):
                detail = project_detail(path[len("/projects/"):])
                if detail is None: return self.not_found(head)
                self.send_json(detail, head=head)
            else:
                self.not_found(head)
        except FileNotFoundError:
            self.not_found(head)
        except Exception:
            self.send_json({"error":"সার্ভারে সমস্যা হয়েছে, একটু পরে আবার চেষ্টা করো"}, 500, head=head)

    def send_video(self, f, head=False):
        size = f.stat().st_size
        start, end, code = 0, size - 1, 200
        m = re.match(r"bytes=(\d*)-(\d*)", self.headers.get("Range",""))
        if m and (m.group(1) or m.group(2)):
            if m.group(1): start = int(m.group(1))
            if m.group(2): end = min(int(m.group(2)), size - 1)
            if start > end or start >= size:
                return self.send_json({"error":"range ঠিক নেই"}, 416, head=head)
            code = 206
        length = end - start + 1
        extra = {"Accept-Ranges":"bytes",
                 "Content-Disposition":f'inline; filename="{f.parent.parent.name}.mp4"'}
        if code == 206: extra["Content-Range"] = f"bytes {start}-{end}/{size}"
        try:
            self._headers(code, "video/mp4", length, extra=extra)
            if head: return
            with f.open("rb") as fh:
                fh.seek(start); left = length
                while left > 0:
                    chunk = fh.read(min(65536, left))
                    if not chunk: break
                    self.wfile.write(chunk); left -= len(chunk)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def do_HEAD(self): self.do_GET(head=True)

    def read_payload(self):
        try: n = int(self.headers.get("Content-Length") or 0)
        except (TypeError, ValueError): n = 0
        if n < 0 or n > MAX_BODY:
            return None
        try:
            payload = json.loads(self.rfile.read(n) or b"{}")
        except Exception:
            return None
        return payload if isinstance(payload, dict) else None

    def do_POST(self):
        path = unquote(urlparse(self.path).path)
        decision_match = re.fullmatch(r"/projects/([^/]+)/decision", path)
        video_match = re.fullmatch(r"/projects/([^/]+)/video", path)
        scene_match = re.fullmatch(r"/projects/([^/]+)/remotion/scene", path)
        remotion_match = re.fullmatch(r"/projects/([^/]+)/remotion/render", path)
        packaging_match = re.fullmatch(r"/projects/([^/]+)/packaging", path)
        publish_match = re.fullmatch(r"/projects/([^/]+)/publish", path)
        if (path not in ("/master","/settings","/topics/refresh","/owner/members",
                         "/providers/key","/providers/key/delete","/providers/order")
                and not decision_match and not video_match and not scene_match
                and not remotion_match and not packaging_match and not publish_match):
            return self.not_found()
        permission = ("final_ok" if decision_match or publish_match else
                      "change_schedule" if path == "/settings" else
                      "manage_members" if path == "/owner/members" else
                      "run_workflow")
        if path.startswith("/providers/"):
            if not require_owner(self.headers):
                return self.send_json({"error":"⛔ শুধু owner পারবে — সঠিক owner token বসাও (নিচের ঘরে) অথবা owner Gmail দিয়ে login করো।"}, 403)
            allowed = True
        else:
            allowed, _who = require(self.headers, permission)
        if not allowed:
            return self.send_json({"error":"Owner permission লাগবে। Google login (owner/member) "
                                           "অথবা সঠিক owner token দাও।"}, 403)
        payload = self.read_payload()
        if payload is None:
            return self.send_json({"error":"ভুল ডেটা পাঠানো হয়েছে। আবার চেষ্টা করো।"}, 400)
        try:
            if path in ("/providers/key","/providers/key/delete","/providers/order"):
                if path == "/providers/order":
                    order = _valid_provider_order(payload.get("order"))
                    if not order:
                        return self.send_json({"error":"ঠিক AI order পাঠাও"}, 400)
                    s = load_settings(); s["provider_order"] = order
                    try: save_settings(s)
                    except OSError:
                        return self.send_json({"error":"Order সেভ করা যায়নি, আবার চেষ্টা করো"}, 500)
                    return self.send_json({"ok":True,"providers":provider_status(),
                        "message":"✅ AI order সেভ হয়েছে — উপরেরটা আগে চলবে।"})
                name = payload.get("provider")
                if name not in PROVIDER_LABELS:
                    return self.send_json({"error":"ঠিক AI বেছে নাও"}, 400)
                keys = load_saved_keys()
                if path == "/providers/key/delete":
                    if name not in keys:
                        env_note = (" এই key Render Environment-এ বসানো — ওখান থেকে মুছতে হবে।"
                                    if os.getenv(_provider_by_name(name)["env"],"").strip() else "")
                        return self.send_json({"error":"এখানে সেভ করা key নেই।"+env_note}, 400)
                    keys.pop(name, None)
                    try: save_saved_keys(keys)
                    except OSError:
                        return self.send_json({"error":"Key মোছা যায়নি, আবার চেষ্টা করো"}, 500)
                    return self.send_json({"ok":True,"providers":provider_status(),
                        "message":f"🗑️ {PROVIDER_LABELS[name]}-এর সেভ করা key মুছে ফেলা হয়েছে।"})
                key = payload.get("key")
                if not isinstance(key, str) or not (8 <= len(key.strip()) <= 500) or any(c.isspace() for c in key.strip()):
                    return self.send_json({"error":"ঠিক API key paste করো (ফাঁকা/ছোট key চলবে না)"}, 400)
                keys[name] = key.strip()
                try: save_saved_keys(keys)
                except OSError:
                    return self.send_json({"error":"Key সেভ করা যায়নি, আবার চেষ্টা করো"}, 500)
                return self.send_json({"ok":True,"providers":provider_status(),
                    "message":f"✅ {PROVIDER_LABELS[name]} key সেভ হয়েছে। ⚠️ Server restart হলে মুছে যেতে পারে — স্থায়ী করতে Render Environment-এ বসাও।"})
            elif path == "/master":
                instruction = payload.get("instruction")
                if not isinstance(instruction, str) or not instruction.strip():
                    return self.send_json({"error":"কী করতে হবে সেটা লিখে দাও (instruction দাও)"}, 400)
                self.send_json(run_master(instruction.strip()[:4000],
                    video_type=payload.get("video_type"), emotion=payload.get("emotion"),
                    trigger_type=payload.get("trigger_type"),
                    workflow_nodes=payload.get("workflow_nodes")))
            elif decision_match:
                folder = project_folder(decision_match.group(1))
                if folder is None: return self.not_found()
                decision = payload.get("decision")
                if decision not in ("approved","rejected"):
                    return self.send_json({"error":"Final OK অথবা Reject বেছে নাও"}, 400)
                record = {"decision":decision,"at":datetime.now(TZ).isoformat()}
                try:
                    (folder/"decision.json").write_text(
                        json.dumps(record, ensure_ascii=False), encoding="utf-8")
                except OSError:
                    return self.send_json({"error":"সিদ্ধান্ত সেভ করা যায়নি, আবার চেষ্টা করো"}, 500)
                try:  # keep manifest gate in sync with Final OK decision
                    mf = folder / "manifest.json"
                    if mf.is_file():
                        man = json.loads(mf.read_text(encoding="utf-8"))
                        man["status"] = "approved" if decision == "approved" else "waiting_ok"
                        mf.write_text(json.dumps(man, ensure_ascii=False, indent=1),
                                      encoding="utf-8")
                except Exception:
                    pass
                state["last_stage"] = "approved" if decision == "approved" else "rejected"
                self.send_json({"ok":True,"project":folder.name,**record,
                    "note":("✅ Final OK সেভ হয়েছে। পরের ধাপের জন্য তৈরি — তবে এখনো কোথাও পোস্ট হয়নি।"
                            if decision == "approved" else
                            "❌ Reject সেভ হয়েছে। এটা পোস্ট হবে না।")})
            elif video_match:
                folder = project_folder(video_match.group(1))
                if folder is None: return self.not_found()
                if video_render.is_rendering(folder):
                    return self.send_json({"error":"ভিডিও ইতিমধ্যে বানানো হচ্ছে — একটু অপেক্ষা করো।",
                                           **video_render.get_status(folder)}, 409)
                script = ""
                for name in ("script_debate","topic_debate"):
                    f = folder / "script" / f"{name}.md"
                    if f.is_file():
                        script = f.read_text(encoding="utf-8", errors="replace")
                        if name == "script_debate": break
                meta = {}
                try:
                    m = json.loads((folder/"meta.json").read_text(encoding="utf-8"))
                    if isinstance(m, dict): meta = m
                except Exception:
                    pass
                chain = _valid_chain(meta.get("workflow_nodes")) or STANDARD_CHAIN
                result = video_render.start_render(
                    folder, script, emotion=meta.get("emotion"),
                    video_type=meta.get("video_type"),
                    use_voice="voice" in chain)
                code = 200 if result.get("state") == "rendering" else 400
                self.send_json(result, code)
            elif scene_match:
                folder = project_folder(scene_match.group(1))
                if folder is None: return self.not_found()
                scene_json, source, errors = make_scene_json(folder)
                if scene_json is None:
                    return self.send_json({"error": "⚠️ " + "; ".join(errors)}, 400)
                self.send_json({"ok": True, "source": source,
                    "scene_count": len(scene_json["scenes"]),
                    "total_seconds": round(sum(x["seconds"] for x in scene_json["scenes"]), 1),
                    "scene": scene_json, "warnings": errors,
                    **remotion_status(folder),
                    "message": "✅ Remotion scene JSON তৈরি হয়েছে।"})
            elif remotion_match:
                folder = project_folder(remotion_match.group(1))
                if folder is None: return self.not_found()
                comp = payload.get("composition")
                code, result = trigger_remotion_render(
                    folder, comp if comp in ("Short", "Long") else "Short")
                self.send_json(result, code)
            elif path == "/topics/refresh":
                self.send_json(refresh_topics())
            elif path == "/owner/members":
                members = auth_google.load_members(str(MEMBERS_FILE))
                email = str(payload.get("email") or "").strip().lower()
                if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
                    return self.send_json({"error":"ঠিক Gmail/email দাও"}, 400)
                if payload.get("action") == "remove":
                    members.pop(email, None)
                else:
                    perms = [x for x in payload.get("permissions", [])
                             if x in auth_google.PERMISSIONS]
                    members[email] = {"permissions": perms}
                try:
                    auth_google.save_members(members, str(MEMBERS_FILE))
                except OSError:
                    return self.send_json({"error":"Member সেভ করা যায়নি, আবার চেষ্টা করো"}, 500)
                self.send_json({"ok": True, "members": members,
                    "note": "⚠️ Render free-তে redeploy হলে member list মুছে যেতে পারে।"})
            elif packaging_match:
                folder = project_folder(packaging_match.group(1))
                if folder is None: return self.not_found()
                try:
                    result = make_packaging(folder)
                except Exception as e:
                    return self.send_json({"error": f"Packaging হয়নি: {type(e).__name__}"}, 500)
                self.send_json({"ok": True, **result,
                    "message": "✅ Caption + thumbnail তৈরি হয়েছে। পোস্ট হয়নি — Final OK লাগবে।"})
            elif publish_match:
                folder = project_folder(publish_match.group(1))
                if folder is None: return self.not_found()
                try:
                    make_packaging(folder)
                except Exception:
                    pass
                detail = project_detail(folder.name)
                approved = detail and detail.get("status") == "approved"
                yt = publish_youtube.yt_status()
                if not approved:
                    return self.send_json({"ok": False, "status": "waiting_final_ok",
                        "publish": yt,
                        "error": "⛔ Final OK ছাড়া পোস্ট হবে না — আগে প্রজেক্টে ✅ Final OK দাও।"}, 409)
                if not yt["youtube_connected"]:
                    return self.send_json({"ok": False, "status": "youtube_not_connected",
                        "publish": yt,
                        "error": "🔒 YouTube OAuth connect হয়নি (env বাকি: " +
                                 ", ".join(yt["missing_env"]) +
                                 ") — Final OK থাকলেও এখন পোস্ট হয়নি।"}, 409)
                try:
                    client = publish_youtube.RealYouTubeClient()
                    result = publish_youtube.publish(folder, client=client)
                except publish_youtube.NotConnected as e:
                    return self.send_json({"ok": False, "status": "youtube_not_connected",
                                           "error": "🔒 " + str(e)}, 409)
                if not result.get("ok"):
                    return self.send_json({"ok": False, "status": "gate_failed",
                        "checks": result.get("checks", {}),
                        "error": "⛔ Publish gate-এ আটকেছে — কোনটা NO দেখো।"}, 409)
                self.send_json({"ok": True, **result,
                    "message": "✅ YouTube-এ scheduled হয়েছে।"})
            else:  # /settings
                s = load_settings()
                if "schedule_time" in payload:
                    t = _valid_time(payload.get("schedule_time"))
                    if not t:
                        return self.send_json({"error":"সময় HH:MM ফরম্যাটে দাও (যেমন 09:00)"}, 400)
                    s["schedule_time"] = t
                if "schedule_enabled" in payload:
                    if not isinstance(payload["schedule_enabled"], bool):
                        return self.send_json({"error":"schedule_enabled true/false দাও"}, 400)
                    s["schedule_enabled"] = payload["schedule_enabled"]
                if "trigger_type" in payload:
                    if payload["trigger_type"] == "gmail":
                        return self.send_json({"error":"📩 Gmail trigger এখনো connect করা হয়নি — Gmail connect ছাড়া এটা চলবে না। Schedule বা Manual trigger ব্যবহার করো।"}, 400)
                    if payload["trigger_type"] not in TRIGGER_TYPES:
                        return self.send_json({"error":"Trigger বেছে নাও: schedule অথবা manual"}, 400)
                    s["trigger_type"] = payload["trigger_type"]
                if "workflow_nodes" in payload:
                    chain = _valid_chain(payload.get("workflow_nodes"))
                    if not chain:
                        return self.send_json({"error":"Workflow-তে অন্তত একটা node রাখো"}, 400)
                    s["workflow_nodes"] = chain
                if "video_type" in payload:
                    if payload["video_type"] not in VIDEO_TYPES:
                        return self.send_json({"error":"ঠিক ভিডিও type বেছে নাও"}, 400)
                    s["video_type"] = payload["video_type"]
                if "section_order" in payload:
                    so = _valid_section_order(payload.get("section_order"))
                    if not so:
                        return self.send_json({"error":"ঠিক section order পাঠাও"}, 400)
                    s["section_order"] = so
                if "provider_order" in payload:
                    po = _valid_provider_order(payload.get("provider_order"))
                    if not po:
                        return self.send_json({"error":"ঠিক AI order পাঠাও"}, 400)
                    s["provider_order"] = po
                if "emotion" in payload:
                    if payload["emotion"] not in EMOTIONS:
                        return self.send_json({"error":"ঠিক emotion বেছে নাও"}, 400)
                    s["emotion"] = payload["emotion"]
                try:
                    save_settings(s)
                except OSError:
                    return self.send_json({"error":"সেটিংস সেভ করা যায়নি (hosting filesystem)। Render-এ SCHEDULE_TIME env বসাও।"}, 500)
                self.send_json({"ok":True,"schedule":s,"next_daily_run":next_run(s),
                    "note":"Render free-তে restart/redeploy হলে এই সেটিংস মুছে যেতে পারে; স্থায়ী করতে Render Environment-এ SCHEDULE_TIME বসাও।"})
        except Exception:
            self.send_json({"error":"সার্ভারে সমস্যা হয়েছে, একটু পরে আবার চেষ্টা করো"}, 500)

    def _method_not_allowed(self):
        self.send_json({"error":"এই পদ্ধতি চলবে না (method not allowed)"}, 405)
    do_PUT = do_PATCH = do_DELETE = do_OPTIONS = _method_not_allowed

if __name__ == "__main__":
    threading.Thread(target=scheduler, daemon=True).start()
    try: port = int(os.getenv("PORT","8000"))
    except ValueError: port = 8000
    print(f"Master Agent running on port {port}, next daily run {next_run()}")
    server = ThreadingHTTPServer(("0.0.0.0",port), H)
    server.daemon_threads = True
    server.serve_forever()
