"""Multi-AI debate + topic system for Master Agent (standalone, stdlib only).

Drop-in design: app.py keeps its PROVIDERS/call_provider/ai(); this module
adds (1) free trending-signal fetchers/parsers, (2) 0-30 topic scoring with
reject rules (topic-system/scoring.md), (3) 4-role debate per stage
(draft -> critique -> verify -> judge) with provider failover and honest
degradation when only one provider key exists (today: only Gemini).

No keys are read here. Callers pass `call(name, system, user) -> str`
which raises on failure (app.py: wrap call_provider). Free only:
different providers' own free tiers, never multiple accounts per provider.
"""
import json
import re
import urllib.request
import xml.etree.ElementTree as ET

# ---------------- scoring (scoring.md: 6 criteria x 0-5 = 30) ----------------
CRITERIA = ("view_velocity", "comment_demand", "competition_gap",
            "free_tool", "beginner_fit", "share_save")
REJECT_FLAGS = ("copied", "unverified_unlimited", "dated_clickbait",
                "unverifiable_limits", "duplicate")

def score_topic(candidate):
    """candidate: {topic, scores:{criterion:0-5}, evidence:{...}, flags:[...]}
    Returns dict with total, verdict, reasons. Evidence is mandatory:
    a score without dated evidence is capped below the make threshold."""
    reasons = []
    flags = [f for f in candidate.get("flags", []) if f in REJECT_FLAGS]
    if flags:
        return {"topic": candidate.get("topic", ""), "total": 0,
                "verdict": "rejected", "reasons": [f"reject:{f}" for f in flags]}
    scores = candidate.get("scores") or {}
    total = 0
    for c in CRITERIA:
        v = scores.get(c, 0)
        v = max(0, min(5, float(v))) if isinstance(v, (int, float)) else 0
        total += v
    ev = candidate.get("evidence") or {}
    has_evidence = bool(ev.get("views") and ev.get("date")
                        and ev.get("comment_demand") and ev.get("gap_note"))
    if not has_evidence:
        reasons.append("evidence_missing: views+date, comment_demand, gap_note required")
        total = min(total, 13)  # cannot pass without proof (MASTER-SKILL gate)
    verdict = "make_now" if total >= 20 else "queue" if total >= 14 else "reject"
    return {"topic": candidate.get("topic", ""), "total": round(total, 1),
            "verdict": verdict, "reasons": reasons}

def rank_candidates(candidates, done_topics=()):
    done = {t.strip().lower() for t in done_topics}
    out = []
    for c in candidates:
        if (c.get("topic", "").strip().lower()) in done:
            c = {**c, "flags": list(c.get("flags", [])) + ["duplicate"]}
        out.append({**c, **score_topic(c)})
    return sorted(out, key=lambda x: x["total"], reverse=True)

# ---------------- free trending signals (no paid API, no key) ----------------
# Honest limits: YouTube search HTML parsing is best-effort (page shape can
# change -> returns [] and caller falls back to queue/backlog). Facebook has
# no free public API for Reels trends: signal is manual/queue only, never faked.
TRENDS_RSS_BD = "https://trends.google.com/trending/rss?geo=BD"
YT_SEARCH = "https://www.youtube.com/results?search_query={q}&sp=CAISBAgCEAE%253D"  # sort by upload date

def _fetch(url, opener=None, timeout=20):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    open_ = opener or urllib.request.urlopen
    with open_(req, timeout=timeout) as r:
        return r.read().decode("utf-8", "replace")

def parse_trends_rss(xml_text):
    """Google Trends daily RSS -> [{title, traffic, news:[titles]}]"""
    items = []
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError:
        return items
    for item in root.iter("item"):
        title = (item.findtext("title") or "").strip()
        if not title:
            continue
        traffic = ""
        news = []
        for el in item.iter():
            if el.tag.endswith("approx_traffic"):
                traffic = (el.text or "").strip()
            if el.tag.endswith("news_item_title") and el.text:
                news.append(el.text.strip())
        items.append({"title": title, "traffic": traffic, "news": news[:3]})
    return items

def parse_youtube_search(html):
    """Best-effort: pull videoRenderer entries from ytInitialData JSON."""
    m = re.search(r"ytInitialData\s*=\s*(\{.+?\});</script>", html, re.S)
    if not m:
        return []
    try:
        data = json.loads(m.group(1))
    except json.JSONDecodeError:
        return []
    videos = []
    def walk(node):
        if isinstance(node, dict):
            vr = node.get("videoRenderer")
            if isinstance(vr, dict):
                title = "".join(r.get("text", "") for r in
                                vr.get("title", {}).get("runs", []))
                views = vr.get("viewCountText", {}).get("simpleText", "")
                age = vr.get("publishedTimeText", {}).get("simpleText", "")
                channel = "".join(r.get("text", "") for r in
                                  vr.get("ownerText", {}).get("runs", []))
                if title:
                    videos.append({"title": title, "views": views,
                                   "age": age, "channel": channel,
                                   "video_id": vr.get("videoId", "")})
            for v in node.values():
                walk(v)
        elif isinstance(node, list):
            for v in node:
                walk(v)
    walk(data)
    return videos[:20]

def channel_rss(channel_id):
    return f"https://www.youtube.com/feeds/videos.xml?channel_id={channel_id}"

def parse_channel_rss(xml_text):
    """Reference-channel uploads (idea/hook signals only, never copy)."""
    out = []
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError:
        return out
    ns = {"a": "http://www.w3.org/2005/Atom", "yt": "http://www.youtube.com/xml/schemas/2015"}
    for e in root.findall("a:entry", ns):
        out.append({"title": (e.findtext("a:title", "", ns) or "").strip(),
                    "published": (e.findtext("a:published", "", ns) or "")[:10],
                    "video_id": (e.findtext("yt:videoId", "", ns) or "").strip()})
    return out

def collect_signals(queries=("বাংলা AI টিউটোরিয়াল", "free AI video Bangla"),
                    channel_ids=(), opener=None):
    """Returns {trends:[], youtube:[], channels:[], errors:[]} — every
    source failure is reported, never silently replaced with fake data."""
    signals = {"trends": [], "youtube": [], "channels": [], "errors": []}
    try:
        signals["trends"] = parse_trends_rss(_fetch(TRENDS_RSS_BD, opener))
    except Exception as e:
        signals["errors"].append(f"google_trends: {type(e).__name__}")
    for q in queries:
        try:
            url = YT_SEARCH.format(q=urllib.request.quote(q))
            signals["youtube"] += parse_youtube_search(_fetch(url, opener))
        except Exception as e:
            signals["errors"].append(f"youtube_search[{q}]: {type(e).__name__}")
    for cid in channel_ids:
        try:
            signals["channels"] += parse_channel_rss(_fetch(channel_rss(cid), opener))
        except Exception as e:
            signals["errors"].append(f"channel_rss[{cid}]: {type(e).__name__}")
    return signals

# ---------------- prompt templates (exact, copy into app.py) ----------------
MASTER_RULES = (
    "You work for Tahsan, Bengali AI-tutorial creator. Simple spoken Bangla, "
    "beginner-friendly, hook first 3 seconds, zero-to-finish steps, honest "
    "free limits, never copy others, end with CTA. Reject weak output; "
    "cut weak lines, add missing steps. Never claim 'unlimited free' "
    "without proof; never teach limit bypass.")

PROMPTS = {
 "candidates": (
    "From these real signals (do not invent view counts; use only numbers "
    "given, mark missing evidence as missing), propose 5-10 ORIGINAL Bengali "
    "AI-tutorial topics for total beginners. For each, output JSON list items: "
    '{{"topic","angle","scores":{{"view_velocity":0-5,"comment_demand":0-5,'
    '"competition_gap":0-5,"free_tool":0-5,"beginner_fit":0-5,"share_save":0-5}},'
    '"evidence":{{"views":"","date":"","comment_demand":"","gap_note":""}},'
    '"flags":[]}}. Flags allowed: copied, unverified_unlimited, '
    "dated_clickbait, unverifiable_limits, duplicate. "
    "Signals:\n{signals}\nAlready done (avoid duplicates): {done}"),
 "draft": "Stage: {stage}. Task: {task}\nContext:\n{context}\n"
          "Produce the best single draft. Self-check against the rules before answering.",
 "critique": "Critique this {stage} draft hard: weak hook, missing beginner "
             "steps, unverified claims, robotic lines. List cuts and additions, "
             "then give the improved full version.\nDraft:\n{draft}",
 "verify": "Verify every factual claim in this {stage} text (free limits, "
           "watermark, cost, tool names). Mark each claim OK / UNVERIFIED / "
           "WRONG. Remove or soften unverified claims. Output the cleaned "
           "full version only, with a short claim list at the end.\nText:\n{text}",
 "judge": "You are the judge. Compare draft vs critiqued version for {stage}. "
          "Pick the stronger parts of each, merge into ONE final version. "
          "No explanation, final version only.\nDraft:\n{draft}\n\nCritiqued:\n{critique}",
 "script": "Write the voiceover script: hook (0-3s, result/pain, no greeting), "
           "promise with honest free limit, numbered zero-to-finish steps "
           "(where the tool is, what to click, where Bangla voice comes from), "
           "warning, prompt-pack comment keyword, CTA (YouTube subscribe). "
           "One idea per line, 5-12 words per line, emotion tag per line "
           "[হুক]/[বিস্ময়]/[প্রশ্ন]/[সতর্ক]/[উৎসাহ]. Topic:\n{context}",
 "packaging": "Give 3 title+thumbnail-text pairs (max 4 words on thumbnail, "
              "simple Bangla + AI/Free keywords, no dated clickbait), "
              "description, hashtags, pinned comment with prompt-pack keyword. "
              "Script:\n{context}",
}

def parse_candidates(text):
    """Tolerant JSON extraction from an LLM reply."""
    m = re.search(r"\[.*\]", text or "", re.S)
    if not m:
        return []
    try:
        data = json.loads(m.group(0))
    except json.JSONDecodeError:
        return []
    return [c for c in data if isinstance(c, dict) and c.get("topic")]

# ---------------- debate engine with failover ----------------
class Debate:
    """providers: ordered names with keys (e.g. ['gemini'] today).
    call(name, system, user) -> str, raises on 429/auth/network.
    Roles rotate across providers; a failed provider is skipped for the
    rest of the run (seamless failover, error never shown mid-work).
    Honesty: result['mode'] is 'multi' only if >=2 distinct providers
    actually contributed, else 'single' (self-critique) — UI must say so."""

    def __init__(self, providers, call):
        self.providers = list(providers)
        self.call = call
        self.dead = set()
        self.used = []

    def _ask(self, prompt, prefer_not=None):
        order = [p for p in self.providers if p not in self.dead]
        if prefer_not and len(order) > 1:
            order.sort(key=lambda p: p == prefer_not)
        errors = []
        for name in order:
            try:
                text = self.call(name, MASTER_RULES, prompt)
                if text and text.strip():
                    if name not in self.used:
                        self.used.append(name)
                    return name, text.strip(), errors
                errors.append(f"{name}: empty")
            except Exception as e:  # 429/auth/network -> failover, mark dead
                self.dead.add(name)
                errors.append(f"{name}: {type(e).__name__}")
        return None, None, errors

    def run_stage(self, stage, task, context):
        """draft -> critique -> verify -> judge. Any role may fail over;
        stage fails only if draft itself cannot be produced."""
        log = []
        d_by, draft, errs = self._ask(
            PROMPTS["draft"].format(stage=stage, task=task, context=context))
        log += errs
        if not draft:
            return {"stage": stage, "status": "all_providers_failed",
                    "errors": log, "output": None, "mode": self._mode()}
        c_by, critique, errs = self._ask(
            PROMPTS["critique"].format(stage=stage, draft=draft), prefer_not=d_by)
        log += errs
        best = critique or draft
        v_by, verified, errs = self._ask(
            PROMPTS["verify"].format(stage=stage, text=best), prefer_not=c_by or d_by)
        log += errs
        if verified:
            best = verified
        j_by, judged, errs = self._ask(
            PROMPTS["judge"].format(stage=stage, draft=draft, critique=best),
            prefer_not=d_by)
        log += errs
        final = judged or best
        return {"stage": stage, "status": "done", "output": final,
                "draft_by": d_by, "critique_by": c_by, "verify_by": v_by,
                "judge_by": j_by, "errors": log, "mode": self._mode()}

    def _mode(self):
        return "multi" if len(self.used) >= 2 else "single"

def pick_topic(debate, signals, done_topics=()):
    """Signals -> candidates (AI) -> scored/ranked (code) -> gate.
    Returns {status: ok|no_topic_passed|all_providers_failed, ranked, chosen}.
    Weak topics are never forced (MASTER-SKILL gate: >=20 with evidence)."""
    sig_text = json.dumps(signals, ensure_ascii=False)[:6000]
    by, text, errs = debate._ask(PROMPTS["candidates"].format(
        signals=sig_text, done=", ".join(done_topics) or "none"))
    if not text:
        return {"status": "all_providers_failed", "errors": errs, "ranked": []}
    ranked = rank_candidates(parse_candidates(text), done_topics)
    chosen = next((c for c in ranked if c["verdict"] == "make_now"), None)
    return {"status": "ok" if chosen else "no_topic_passed",
            "ranked": ranked, "chosen": chosen, "candidates_by": by,
            "mode": debate._mode(),
            "note": None if chosen else
                    "কোনো টপিক ২০+ স্কোর পায়নি — দুর্বল টপিক জোর করে বানানো হবে না।"}
