#!/usr/bin/env python3
"""Workstream D — YouTube publish/caption/thumbnail/analytics module.

HONEST STATE (2026-12-17): YouTube OAuth is NOT connected, Facebook is NOT
connected. Nothing here uploads anything for real. Default client is a MOCK.
Real upload requires OAuth token env vars (see publish-analytics.md) and the
google-api-python-client library; without them RealYouTubeClient refuses.

Rules enforced in code:
- Final OK gate: manifest status must be "approved" or publish() STOPs.
- Two-stage: this is Stage-2 only; it consumes a ready-package folder
  (manifest.json + videos + thumbnail + script) from publish-automation/.
- Schedule: long 19:30, Short 21:00 Asia/Dhaka (publishAt, private until then).
- No secrets in code: credentials only from environment variables.
"""
import json, os, subprocess, sys
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

DHAKA = ZoneInfo("Asia/Dhaka")
LONG_TIME = (19, 30)    # 7:30 PM Asia/Dhaka
SHORT_TIME = (21, 0)    # 9:00 PM Asia/Dhaka
REQUIRED = ["video_short", "video_long", "title", "description", "tags",
            "thumbnail", "script", "publish_time", "status"]
THUMBNAIL_PY = Path(__file__).parent.parent / "motion-template" / "thumbnail.py"
BASE = Path(__file__).parent
YT_ENV = ("YT_CLIENT_ID", "YT_CLIENT_SECRET", "YT_REFRESH_TOKEN")

def yt_status():
    """Honest connection state: env names only, never values."""
    missing = [k for k in YT_ENV if not os.environ.get(k, "").strip()]
    return {"youtube_connected": not missing, "missing_env": missing,
            "note": ("YouTube OAuth env সেট আছে — তবু প্রথম private test upload "
                     "যাচাই না হলে 'connected' প্রমাণিত নয়।" if not missing else
                     "🔒 YouTube OAuth connect হয়নি — Final OK থাকলেও এখন পোস্ট হবে না।")}


class NotConnected(RuntimeError):
    pass


# ---------- schedule ----------
def next_slot(kind: str, now: datetime | None = None) -> datetime:
    """Next publish datetime (Asia/Dhaka) for 'long' (19:30) or 'short' (21:00)."""
    h, m = LONG_TIME if kind == "long" else SHORT_TIME
    now = now or datetime.now(DHAKA)
    slot = now.replace(hour=h, minute=m, second=0, microsecond=0)
    if slot <= now:
        slot += timedelta(days=1)
    return slot


def publish_at_rfc3339(kind: str, now: datetime | None = None) -> str:
    return next_slot(kind, now).astimezone(ZoneInfo("UTC")).strftime("%Y-%m-%dT%H:%M:%SZ")


# ---------- caption / description / tags ----------
def build_caption(title: str, summary: str, prompt_keyword: str = "PROMPT",
                  hashtags=("#AI", "#FreeAI", "#Bangla", "#Shorts")) -> dict:
    """Deterministic packaging template (AI debate fills title/summary upstream)."""
    title = title.strip()[:100]  # YouTube title limit
    description = (
        f"{summary.strip()}\n\n"
        f"🎁 ফ্রি prompt/instruction pack পেতে কমেন্টে লিখো: {prompt_keyword}\n"
        f"🔔 নতুন AI টুলের আপডেট পেতে Subscribe করো।\n\n"
        + " ".join(hashtags)
    )[:5000]
    tags = ["AI", "free AI tools", "Bangla tutorial", "AI video",
            "motion graphics", "Shorts"][:15]
    return {"title": title, "description": description, "tags": tags}


# ---------- thumbnail ----------
def make_thumbnail(cfg: dict, out_png: Path) -> Path:
    """1280x720 PNG with Pillow + bundled Bangla fonts (works deployed,
    no motion-template folder needed). cfg: thumbnail_text/title/topic,
    accent (#hex), badge."""
    import re
    from PIL import Image, ImageDraw, ImageFont
    out_png.parent.mkdir(parents=True, exist_ok=True)
    text = cfg.get("thumbnail_text") or cfg.get("title") or cfg.get("topic", "AI ভিডিও")
    badge = cfg.get("badge", "FREE")
    try:
        h = str(cfg.get("accent", "#ffb300")).lstrip("#")
        accent = tuple(int(h[i:i+2], 16) for i in (0, 2, 4))
    except Exception:
        accent = (255, 179, 0)
    fb = BASE / "fonts" / "NotoSansBengali-Bold.ttf"
    latin = BASE / "fonts" / "NotoSans-Bold.ttf"
    def font(path, size):
        return ImageFont.truetype(str(path), int(size))
    def wfont(w, size):
        return font(latin if re.search(r"[A-Za-z0-9]", w) and
                    not re.search(r"[\u0980-\u09FF]", w) else fb, size)
    def tw(d, t, size):
        sp = d.textlength(" ", font=font(fb, size))
        ws = t.split()
        return sum(d.textlength(w, font=wfont(w, size)) for w in ws) + sp * max(0, len(ws) - 1)
    def draw_mixed(d, xy, t, size, fill):
        x, y = xy; sp = d.textlength(" ", font=font(fb, size))
        for w in t.split():
            f = wfont(w, size); d.text((x, y), w, font=f, fill=fill)
            x += d.textlength(w, font=f) + sp
    def wrap(d, t, size, maxw):
        lines, cur = [], ""
        for w in t.split():
            cand = (cur + " " + w).strip()
            if tw(d, cand, size) <= maxw or not cur: cur = cand
            else: lines.append(cur); cur = w
        if cur: lines.append(cur)
        return lines
    W, H = 1280, 720
    img = Image.new("RGB", (W, H), (10, 14, 28)); d = ImageDraw.Draw(img, "RGBA")
    for i in range(0, W, 64): d.line([(i, 0), (i, H)], fill=(255, 255, 255, 14))
    for i in range(0, H, 64): d.line([(0, i), (W, i)], fill=(255, 255, 255, 14))
    d.ellipse([W-420, -220, W+180, 380], fill=accent + (46,))
    d.rounded_rectangle([56, 52, 56 + tw(d, badge, 54) + 64, 140], 28, fill=accent)
    draw_mixed(d, (88, 64), badge, 54, (8, 12, 20))
    size = 150; lines = wrap(d, text, size, W - 140)
    while (len(lines) > 3 or max(tw(d, l, size) for l in lines) > W - 140) and size > 60:
        size -= 10; lines = wrap(d, text, size, W - 140)
    y = (H - len(lines) * size * 1.18) // 2 + 40
    for l in lines:
        draw_mixed(d, ((W - tw(d, l, size)) // 2 + 4, y + 4), l, size, (0, 0, 0))
        draw_mixed(d, ((W - tw(d, l, size)) // 2, y), l, size, (255, 255, 255))
        y += size * 1.18
    d.rectangle([0, H - 16, W, H], fill=accent)
    img.save(out_png)
    return out_png


# ---------- gates ----------
def gates(manifest: dict, pkg: Path) -> dict:
    checks = {
        "manifest_has_all_fields": all(k in manifest for k in REQUIRED),
        "status_is_approved_FINAL_OK": manifest.get("status") == "approved",
        "title_not_empty": bool(str(manifest.get("title", "")).strip()),
        "tags_present": isinstance(manifest.get("tags"), list) and len(manifest["tags"]) > 0,
        "publish_time_set": bool(manifest.get("publish_time")),
    }
    for f in ["thumbnail", "script"]:
        checks[f"file_exists_{f}"] = bool(manifest.get(f)) and (pkg / manifest[f]).exists()
    # App currently renders Short only; require >=1 real video file,
    # never fake a long video that does not exist.
    checks["file_exists_video"] = any(
        manifest.get(f) and (pkg / manifest[f]).exists()
        for f in ("video_short", "video_long"))
    return checks


# ---------- clients ----------
class MockYouTubeClient:
    """Records calls, uploads nothing. For tests/dry-run only."""
    def __init__(self):
        self.calls = []

    def upload(self, video: Path, meta: dict, publish_at: str) -> dict:
        self.calls.append(("upload", video.name, meta["title"], publish_at))
        return {"id": f"mock-{video.stem}", "status": "scheduled(mock)"}

    def set_thumbnail(self, video_id: str, png: Path) -> dict:
        self.calls.append(("thumbnail", video_id, png.name))
        return {"ok": True}

    def analytics(self, video_id: str) -> dict:
        return {"video_id": video_id, "views": 0, "likes": 0, "comments": 0,
                "note": "mock — OAuth connect হলে আসল data আসবে"}

    def comments(self, video_id: str, max_results: int = 20) -> list:
        return []


class RealYouTubeClient:
    """Real Data API v3 client. Refuses unless OAuth env vars + library exist.

    Env: YT_CLIENT_ID, YT_CLIENT_SECRET, YT_REFRESH_TOKEN (never hardcode).
    Scopes needed: youtube.upload, youtube.readonly (analytics/comments),
    yt-analytics.readonly (optional, for Analytics API reports).
    """
    def __init__(self):
        missing = [k for k in ("YT_CLIENT_ID", "YT_CLIENT_SECRET", "YT_REFRESH_TOKEN")
                   if not os.environ.get(k)]
        if missing:
            raise NotConnected(
                "YouTube OAuth connect হয়নি — env বাকি: " + ", ".join(missing))
        try:
            from google.oauth2.credentials import Credentials
            from googleapiclient.discovery import build
        except ImportError as e:
            raise NotConnected(f"google-api-python-client install হয়নি: {e}")
        creds = Credentials(
            token=None, refresh_token=os.environ["YT_REFRESH_TOKEN"],
            client_id=os.environ["YT_CLIENT_ID"],
            client_secret=os.environ["YT_CLIENT_SECRET"],
            token_uri="https://oauth2.googleapis.com/token")
        self.yt = build("youtube", "v3", credentials=creds)

    def upload(self, video: Path, meta: dict, publish_at: str) -> dict:
        from googleapiclient.http import MediaFileUpload
        body = {"snippet": {"title": meta["title"], "description": meta["description"],
                            "tags": meta["tags"], "categoryId": "28"},
                "status": {"privacyStatus": "private", "publishAt": publish_at,
                           "selfDeclaredMadeForKids": False}}
        req = self.yt.videos().insert(part="snippet,status", body=body,
                                      media_body=MediaFileUpload(str(video), resumable=True))
        resp = None
        while resp is None:
            _, resp = req.next_chunk()
        return resp

    def set_thumbnail(self, video_id: str, png: Path) -> dict:
        from googleapiclient.http import MediaFileUpload
        return self.yt.thumbnails().set(videoId=video_id,
                                        media_body=MediaFileUpload(str(png))).execute()

    def analytics(self, video_id: str) -> dict:
        r = self.yt.videos().list(part="statistics", id=video_id).execute()
        items = r.get("items", [])
        return items[0]["statistics"] if items else {}

    def comments(self, video_id: str, max_results: int = 20) -> list:
        r = self.yt.commentThreads().list(part="snippet", videoId=video_id,
                                           maxResults=max_results).execute()
        return [i["snippet"]["topLevelComment"]["snippet"] for i in r.get("items", [])]


# ---------- publish (Stage-2) ----------
def publish(pkg_dir, client=None, now: datetime | None = None) -> dict:
    pkg = Path(pkg_dir)
    manifest = json.loads((pkg / "manifest.json").read_text(encoding="utf-8"))
    checks = gates(manifest, pkg)
    for k, v in checks.items():
        print(f"{'YES' if v else 'NO '}  {k}")
    if not all(checks.values()):
        print("STOP: একটা NO আছে — publish হবে না (Final OK ছাড়া কখনোই না)।")
        return {"ok": False, "checks": checks}
    client = client or MockYouTubeClient()
    meta = {"title": manifest["title"], "description": manifest["description"],
            "tags": manifest["tags"]}
    results = {}
    for kind, field in (("long", "video_long"), ("short", "video_short")):
        if not manifest.get(field) or not (pkg / manifest[field]).exists():
            continue  # only publish videos that really exist
        at = publish_at_rfc3339(kind, now)
        res = client.upload(pkg / manifest[field], meta, at)
        client.set_thumbnail(res["id"], pkg / manifest["thumbnail"])
        results[kind] = {"video_id": res["id"], "publish_at_utc": at}
        print(f"{kind}: {res['id']} scheduled {at} (UTC) = "
              f"{next_slot(kind, now):%Y-%m-%d %H:%M} Asia/Dhaka")
    return {"ok": True, "results": results,
            "mock": isinstance(client, MockYouTubeClient)}


# ---------- self-test (mocked) ----------
def self_test() -> int:
    import tempfile
    assert next_slot("long", datetime(2026, 12, 17, 10, 0, tzinfo=DHAKA)).hour == 19
    assert next_slot("short", datetime(2026, 12, 17, 22, 0, tzinfo=DHAKA)).day == 18
    cap = build_caption("ফ্রি AI ভিডিও", "সারসংক্ষেপ")
    assert "PROMPT" in cap["description"] and len(cap["title"]) <= 100
    with tempfile.TemporaryDirectory() as td:
        pkg = Path(td)
        for f in ("video-short.mp4", "video-long.mp4", "thumbnail.png", "script.txt"):
            (pkg / f).write_bytes(b"x")
        base = {"video_short": "video-short.mp4", "video_long": "video-long.mp4",
                "title": "টেস্ট", "description": "d", "tags": ["AI"],
                "thumbnail": "thumbnail.png", "script": "script.txt",
                "publish_time": "2026-12-17T19:30:00", "status": "waiting_ok"}
        (pkg / "manifest.json").write_text(json.dumps(base, ensure_ascii=False))
        assert publish(pkg)["ok"] is False, "waiting_ok must STOP"
        base["status"] = "approved"
        (pkg / "manifest.json").write_text(json.dumps(base, ensure_ascii=False))
        client = MockYouTubeClient()
        out = publish(pkg, client=client,
                      now=datetime(2026, 12, 17, 10, 0, tzinfo=DHAKA))
        assert out["ok"] and out["mock"] and len(client.calls) == 4
        assert client.analytics("x")["views"] == 0 and client.comments("x") == []
    try:
        RealYouTubeClient()
        raise AssertionError("real client must refuse without OAuth env")
    except NotConnected:
        pass
    print("SELF-TEST PASS (mock only — nothing uploaded, OAuth not connected)")
    return 0


if __name__ == "__main__":
    if "--self-test" in sys.argv:
        sys.exit(self_test())
    pkg = sys.argv[1] if len(sys.argv) > 1 else "../publish-automation/ready-package-example"
    real = "--real" in sys.argv
    client = RealYouTubeClient() if real else MockYouTubeClient()
    sys.exit(0 if publish(pkg, client=client)["ok"] else 1)
