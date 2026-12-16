"""Tahsan Master Agent backend - stdlib only, no dependencies.
Run: python3 app.py  (PORT env, default 8000)
Keys come from environment variables only, never from code.
Optional owner lock: set OWNER_TOKEN env; then POST /master and
POST /settings need header X-Owner-Token with that value."""
import hmac, json, os, re, threading, time, urllib.request, urllib.error
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse, unquote
from zoneinfo import ZoneInfo
import video_render
import remotion_scene

BASE = Path(__file__).parent
ICONS = (BASE / "icons").resolve()
PROJECTS = BASE / "projects"; PROJECTS.mkdir(exist_ok=True)
SETTINGS_FILE = BASE / "settings.json"
TZ = ZoneInfo("Asia/Dhaka")
MAX_BODY = 32 * 1024

# One legit key per provider (their own free tiers). Priority order:
PROVIDERS = [
    {"name":"gemini","env":"GEMINI_API_KEY","base":"https://generativelanguage.googleapis.com/v1beta/openai","model":os.getenv("GEMINI_MODEL","gemini-3.5-flash-lite")},
    {"name":"groq","env":"GROQ_API_KEY","base":"https://api.groq.com/openai/v1","model":os.getenv("GROQ_MODEL","llama-3.3-70b-versatile")},
    {"name":"openrouter","env":"OPENROUTER_API_KEY","base":"https://openrouter.ai/api/v1","model":os.getenv("OPENROUTER_MODEL","meta-llama/llama-3.3-70b-instruct:free")},
    {"name":"cerebras","env":"CEREBRAS_API_KEY","base":"https://api.cerebras.ai/v1","model":os.getenv("CEREBRAS_MODEL","llama-3.3-70b")},
    {"name":"mistral","env":"MISTRAL_API_KEY","base":"https://api.mistral.ai/v1","model":os.getenv("MISTRAL_MODEL","mistral-small-latest")},
]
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

def load_settings():
    s = {"schedule_time": _valid_time(os.getenv("SCHEDULE_TIME")) or "09:00",
         "schedule_enabled": os.getenv("SCHEDULE_ENABLED","1").strip().lower() not in ("0","false","no","off"),
         "trigger_type": "schedule", "workflow_nodes": list(STANDARD_CHAIN),
         "video_type": "ai_tutorial", "emotion": "energetic"}
    try:
        saved = json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
        if isinstance(saved, dict):
            if _valid_time(saved.get("schedule_time")): s["schedule_time"] = saved["schedule_time"]
            if isinstance(saved.get("schedule_enabled"), bool): s["schedule_enabled"] = saved["schedule_enabled"]
            if saved.get("trigger_type") in TRIGGER_TYPES: s["trigger_type"] = saved["trigger_type"]
            if _valid_chain(saved.get("workflow_nodes")): s["workflow_nodes"] = _valid_chain(saved["workflow_nodes"])
            if saved.get("video_type") in VIDEO_TYPES: s["video_type"] = saved["video_type"]
            if saved.get("emotion") in EMOTIONS: s["emotion"] = saved["emotion"]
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
def key_of(p): return os.getenv(p["env"],"").strip()
def available(): return [p for p in PROVIDERS if key_of(p)]

def call_provider(p, system, user, timeout=60):
    body = json.dumps({"model":p["model"],"messages":[
        {"role":"system","content":system},{"role":"user","content":user}]}).encode()
    req = urllib.request.Request(p["base"]+"/chat/completions", data=body,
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
                "instruction":instruction[:500],"created_at":now.isoformat()}
        try:
            (folder/"meta.json").write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")
        except OSError:
            pass
        style = (f"Video type: {VIDEO_TYPES[video_type][0]} — {VIDEO_TYPES[video_type][1]} "
                 f"Emotion/tone: {EMOTIONS[emotion][0]} — {EMOTIONS[emotion][1]} "
                 f"Write every line in this type and emotion.")
        results = []; context = instruction + "\n" + style
        for name, task in stages:
            state["last_stage"] = name
            draft = ai(MASTER_RULES, f"Instruction: {context}\nStage: {name}. {task}")
            if not draft["text"]:
                results.append({"stage":name,"status":"all_providers_failed","errors":draft.get("errors",[])})
                break
            critique = ai(MASTER_RULES,
                f"Critique and improve this {name} output. Fix weak parts, keep best:\n{draft['text']}",
                exclude=(draft["provider"],))
            final = critique["text"] or draft["text"]
            try:
                (folder/"script"/f"{name}.md").write_text(final, encoding="utf-8")
            except OSError:
                pass  # read-only/ephemeral FS must not kill the run
            results.append({"stage":name,"status":"done","draft_by":draft["provider"],
                            "critique_by":critique["provider"],"output":final})
            context += f"\n\n[{name}]\n{final[:2000]}"
        state.update(last_stage="awaiting_final_ok", last_run=datetime.now(TZ).isoformat())
        state["history"] = (state["history"] + [
            {"instruction":instruction[:200],"project":folder.name,"at":state["last_run"]}])[-20:]
        return {"status":"awaiting_final_ok","project":folder.name,"stages":results,
                "meta":meta,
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
            "status":decision["decision"] if decision else "awaiting_final_ok"}

def owner_ok(headers):
    token = os.getenv("OWNER_TOKEN","").strip()
    if not token: return True  # lock not configured yet (dashboard warns)
    return hmac.compare_digest(headers.get("X-Owner-Token",""), token)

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
                    "providers":[{"name":p["name"],"key_set":bool(key_of(p)),"model":p["model"]}
                                 for p in PROVIDERS],
                    "any_key": bool(available()),
                    "owner_lock": bool(os.getenv("OWNER_TOKEN","").strip()),
                    "stage":state["last_stage"],"last_run":state["last_run"],
                    "schedule":s,"next_daily_run":next_run(s),
                    "remotion":remotion_status(),
                    "projects":sorted(d.name for d in PROJECTS.iterdir() if d.is_dir())}, head=head)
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
        if (path not in ("/master","/settings") and not decision_match
                and not video_match and not scene_match and not remotion_match):
            return self.not_found()
        if not owner_ok(self.headers):
            return self.send_json({"error":"Owner permission লাগবে। সঠিক owner token দাও।"}, 403)
        payload = self.read_payload()
        if payload is None:
            return self.send_json({"error":"ভুল ডেটা পাঠানো হয়েছে। আবার চেষ্টা করো।"}, 400)
        try:
            if path == "/master":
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
