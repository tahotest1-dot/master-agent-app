"""Tahsan Master Agent backend - stdlib only, no dependencies.
Run: python3 app.py  (PORT env, default 8000)
Keys come from environment variables only, never from code."""
import json, os, re, threading, time, urllib.request, urllib.error
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from zoneinfo import ZoneInfo

BASE = Path(__file__).parent
PROJECTS = BASE / "projects"; PROJECTS.mkdir(exist_ok=True)
TZ = ZoneInfo("Asia/Dhaka")

# One legit key per provider (their own free tiers). Priority order:
PROVIDERS = [
    {"name":"gemini","env":"GEMINI_API_KEY","base":"https://generativelanguage.googleapis.com/v1beta/openai","model":os.getenv("GEMINI_MODEL","gemini-2.5-flash")},
    {"name":"groq","env":"GROQ_API_KEY","base":"https://api.groq.com/openai/v1","model":os.getenv("GROQ_MODEL","llama-3.3-70b-versatile")},
    {"name":"openrouter","env":"OPENROUTER_API_KEY","base":"https://openrouter.ai/api/v1","model":os.getenv("OPENROUTER_MODEL","meta-llama/llama-3.3-70b-instruct:free")},
    {"name":"cerebras","env":"CEREBRAS_API_KEY","base":"https://api.cerebras.ai/v1","model":os.getenv("CEREBRAS_MODEL","llama-3.3-70b")},
    {"name":"mistral","env":"MISTRAL_API_KEY","base":"https://api.mistral.ai/v1","model":os.getenv("MISTRAL_MODEL","mistral-small-latest")},
]
state = {"last_stage":"idle","last_run":None,"history":[]}

def key_of(p): return os.getenv(p["env"],"").strip()
def available(): return [p for p in PROVIDERS if key_of(p)]

def call_provider(p, system, user, timeout=60):
    body=json.dumps({"model":p["model"],"messages":[{"role":"system","content":system},{"role":"user","content":user}]}).encode()
    req=urllib.request.Request(p["base"]+"/chat/completions",data=body,
        headers={"Content-Type":"application/json","Authorization":"Bearer "+key_of(p)})
    with urllib.request.urlopen(req,timeout=timeout) as r:
        data=json.loads(r.read())
    return data["choices"][0]["message"]["content"]

def ai(system, user, exclude=()):
    """Seamless failover: try providers in order, skip on 429/error."""
    errors=[]
    for p in available():
        if p["name"] in exclude: continue
        try: return {"provider":p["name"],"text":call_provider(p,system,user)}
        except Exception as e: errors.append(f'{p["name"]}: {type(e).__name__}')
    return {"provider":None,"text":None,"errors":errors}

MASTER_RULES = ("You work for Tahsan, Bengali AI-tutorial creator. Simple spoken Bangla, "
 "beginner-friendly, hook first 3 seconds, zero-to-finish steps, honest free limits, "
 "never copy others, end with CTA. Draft, then self-check: cut weak lines, add missing steps.")

STAGES = [
 ("topic_debate","Pick ONE trending Bengali AI-tutorial topic. Give topic, why now, competitor gap, score /100. Reject weak topics."),
 ("script_debate","Write the voiceover script: hook, promise, numbered steps, free-limit warning, prompt-pack giveaway, CTA. Short lines, emotion tag per line."),
 ("packaging","Give 3 title+thumbnail text pairs, description, hashtags, pinned comment. YouTube subscribe CTA."),
]

def run_master(instruction):
    if not available():
        return {"status":"key_needed","message":"কোনো API key সেট নেই। .env / hosting settings-এ অন্তত একটা ফ্রি key বসাও (Gemini/Groq/OpenRouter/Cerebras/Mistral)।","stages":[]}
    slug = re.sub(r'[^a-z0-9]+','-',instruction.lower())[:40].strip('-') or "video"
    folder = PROJECTS / f'{datetime.now(TZ):%Y-%m-%d}-{slug}'
    for sub in ("script","voice","video","thumbnail"): (folder/sub).mkdir(parents=True,exist_ok=True)
    results=[]; context=instruction
    for name, task in STAGES:
        state["last_stage"]=name
        draft = ai(MASTER_RULES, f"Instruction: {context}\nStage: {name}. {task}")
        if not draft["text"]:
            results.append({"stage":name,"status":"all_providers_failed","errors":draft.get("errors",[])}); break
        critique = ai(MASTER_RULES, f"Critique and improve this {name} output. Fix weak parts, keep best:\n{draft['text']}",
                      exclude=(draft["provider"],))
        final = critique["text"] or draft["text"]
        (folder/"script"/f"{name}.md").write_text(final,encoding="utf-8")
        results.append({"stage":name,"status":"done","draft_by":draft["provider"],
                        "critique_by":critique["provider"],"output":final})
        context += f"\n\n[{name}]\n{final[:2000]}"
    state.update(last_stage="awaiting_final_ok",last_run=datetime.now(TZ).isoformat())
    state["history"].append({"instruction":instruction,"project":folder.name,"at":state["last_run"]})
    return {"status":"awaiting_final_ok","project":folder.name,"stages":results,
            "note":"Final OK ছাড়া কিছু পোস্ট হবে না।"}

def next_run():
    now=datetime.now(TZ); nxt=now.replace(hour=9,minute=0,second=0,microsecond=0)
    if nxt<=now: nxt+=timedelta(days=1)
    return nxt.isoformat()

def scheduler():
    """Daily 9AM Asia/Dhaka: prepare today's package automatically."""
    while True:
        now=datetime.now(TZ); nxt=now.replace(hour=9,minute=0,second=0,microsecond=0)
        if nxt<=now: nxt+=timedelta(days=1)
        time.sleep(min((nxt-now).total_seconds(),3600))
        if datetime.now(TZ)>=nxt:
            run_master("আজকের ট্রেন্ডিং বাংলা AI টিউটোরিয়াল টপিক বেছে পুরো প্যাকেজ তৈরি করো")

class H(BaseHTTPRequestHandler):
    def log_message(self,*a): pass
    def send_json(self,obj,code=200):
        b=json.dumps(obj,ensure_ascii=False).encode()
        self.send_response(code); self.send_header("Content-Type","application/json; charset=utf-8")
        self.send_header("Content-Length",str(len(b))); self.end_headers(); self.wfile.write(b)
    def do_GET(self):
        if self.path in ("/","/index.html"):
            b=(BASE/"dashboard.html").read_bytes()
            self.send_response(200); self.send_header("Content-Type","text/html; charset=utf-8")
            self.send_header("Content-Length",str(len(b))); self.end_headers(); self.wfile.write(b)
        elif self.path in ("/manifest.json","/sw.js") or self.path.startswith("/icons/"):
            rel=self.path.lstrip("/")
            f=(BASE/rel).resolve()
            if BASE.resolve() not in f.parents or not f.is_file():
                return self.send_json({"error":"not found"},404)
            ctype={".json":"application/manifest+json; charset=utf-8",
                   ".js":"application/javascript; charset=utf-8",
                   ".png":"image/png"}.get(f.suffix,"application/octet-stream")
            b=f.read_bytes()
            self.send_response(200); self.send_header("Content-Type",ctype)
            if self.path=="/sw.js": self.send_header("Service-Worker-Allowed","/")
            self.send_header("Content-Length",str(len(b))); self.end_headers(); self.wfile.write(b)
        elif self.path=="/health": self.send_json({"ok":True,"time":datetime.now(TZ).isoformat()})
        elif self.path=="/status":
            self.send_json({"providers":[{"name":p["name"],"key_set":bool(key_of(p)),"model":p["model"]} for p in PROVIDERS],
                            "stage":state["last_stage"],"last_run":state["last_run"],"next_daily_run":next_run(),
                            "projects":sorted(d.name for d in PROJECTS.iterdir() if d.is_dir())})
        else: self.send_json({"error":"not found"},404)
    def do_POST(self):
        if self.path=="/master":
            n=int(self.headers.get("Content-Length",0))
            try: payload=json.loads(self.rfile.read(n) or b"{}")
            except Exception: payload={}
            instruction=(payload.get("instruction") or "").strip()
            if not instruction: return self.send_json({"error":"instruction দাও"},400)
            self.send_json(run_master(instruction))
        else: self.send_json({"error":"not found"},404)

if __name__=="__main__":
    threading.Thread(target=scheduler,daemon=True).start()
    port=int(os.getenv("PORT","8000"))
    print(f"Master Agent running on port {port}, next daily run {next_run()}")
    ThreadingHTTPServer(("0.0.0.0",port),H).serve_forever()
