#!/usr/bin/env python3
"""Thin wrapper around the wm-contact-sheet Vercel app + Supabase storage.

All stages of the series-video-producer skill call functions here. Keeps
basic auth, base URLs, JSON handling, and retry logic in one place.

CLI entry points for use from shell/agent:
    python api.py list
    python api.py bundle --project <id>
    python api.py provision --series-id ... --title ... --aspect 9:16 --voice-id ...
    python api.py upload-script --project <id> --script-file <path>
    python api.py set-prompts --project <id> --prompts-json <path> [--replace]
    python api.py tts --project <id>
    python api.py transcribe --project <id>
    python api.py align --project <id>
    python api.py resegment --project <id> [--pause-thresh 0.15]
    python api.py patch-frame --project <id> --seg VO_000 --url <https://...>
    python api.py patch-meta --project <id> --json '{"aspect":"9:16"}'
"""
from __future__ import annotations
import argparse, base64, json, os, sys, time, urllib.request, urllib.error
from pathlib import Path

BASE = os.environ.get("WM_BASE", "").rstrip("/")
USER = os.environ.get("WM_USER", "")
PASS = os.environ.get("WM_PASS", "")

SUPABASE_URL = os.environ.get("SUPABASE_URL", "").rstrip("/")
SUPABASE_BUCKET = os.environ.get("SUPABASE_BUCKET", "wm-contact-sheet")


def _require_env(name: str, value: str) -> str:
    if not value:
        raise RuntimeError(f"{name} is required. Copy .env.example to .env and export it before running.")
    return value


BASE = _require_env("WM_BASE", BASE)
USER = _require_env("WM_USER", USER)
PASS = _require_env("WM_PASS", PASS)
SUPABASE_URL = _require_env("SUPABASE_URL", SUPABASE_URL)
_AUTH = base64.b64encode(f"{USER}:{PASS}".encode()).decode()


class ApiError(Exception):
    pass


def _request(method: str, path: str, body: dict | None = None, timeout: int = 60) -> dict:
    url = f"{BASE}{path}" if path.startswith("/") else path
    data = None
    headers = {"Authorization": f"Basic {_AUTH}", "Accept": "application/json"}
    if body is not None:
        data = json.dumps(body).encode()
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                raw = r.read().decode()
                if not raw:
                    return {}
                return json.loads(raw)
        except urllib.error.HTTPError as e:
            # 5xx → retry with backoff; 4xx → fail fast.
            if e.code >= 500 and attempt < 2:
                time.sleep(2 ** attempt)
                continue
            try:
                detail = e.read().decode()[:400]
            except Exception:
                detail = ""
            raise ApiError(f"{method} {path} → {e.code} {e.reason}: {detail}") from e
        except urllib.error.URLError as e:
            if attempt < 2:
                time.sleep(2 ** attempt)
                continue
            raise ApiError(f"{method} {path} → network: {e}") from e
    raise ApiError(f"{method} {path} → exhausted retries")


def list_projects() -> list[dict]:
    return _request("GET", "/api/projects").get("projects", [])


def bundle(project_id: str) -> dict:
    return _request("GET", f"/api/projects/{project_id}", timeout=30)


def create_series(series_id: str, title: str, framework: str = "") -> dict:
    return _request("POST", "/api/series", {
        "id": series_id,
        "title": title,
        "framework": framework,
    })


def create_episode(series_id: str, episode_num: int, title: str, aspect: str = "9:16") -> dict:
    # The app auto-generates the project id from series + slug.
    return _request("POST", f"/api/series/{series_id}/episodes", {
        "episode_number": episode_num,
        "title": title,
        "aspect": aspect,
    })


def patch_meta(project_id: str, updates: dict) -> dict:
    return _request("PATCH", f"/api/projects/{project_id}", updates)


def set_voice(project_id: str, voice_id: str, voice_name: str = "") -> dict:
    return _request("PUT", f"/api/projects/{project_id}/voice", {
        "voice_id": voice_id,
        "voice_name": voice_name or voice_id,
    })


def upload_script(project_id: str, script_text: str) -> dict:
    """PUT /api/projects/{id}/script. Endpoint reads `req.text()` raw, so the
    body must be the literal narration text — NOT JSON-wrapped. The legacy
    wrapper sent `{"script": "..."}` which got stored verbatim and ElevenLabs
    then spoke the JSON markers out loud."""
    url = f"{BASE}/api/projects/{project_id}/script"
    req = urllib.request.Request(url, data=script_text.encode("utf-8"),
                                 method="PUT", headers={
        "Authorization": f"Basic {_AUTH}",
        "Content-Type": "text/plain; charset=utf-8",
    })
    with urllib.request.urlopen(req, timeout=30) as r:
        raw = r.read().decode()
        return json.loads(raw) if raw else {}


def tts(project_id: str, voice_id: str = "", voice_name: str = "",
        model_id: str = "eleven_multilingual_v2",
        voice_settings: dict | None = None) -> dict:
    body: dict = {"model_id": model_id}
    if voice_id:
        body["voice_id"] = voice_id
    if voice_name:
        body["voice_name"] = voice_name
    if voice_settings:
        body["voice_settings"] = voice_settings
    return _request("POST", f"/api/projects/{project_id}/tts", body, timeout=300)


def transcribe(project_id: str) -> dict:
    return _request("POST", f"/api/projects/{project_id}/transcribe", {}, timeout=180)


def words(project_id: str) -> dict:
    return _request("GET", f"/api/projects/{project_id}/words")


def align(project_id: str) -> dict:
    return _request("POST", f"/api/projects/{project_id}/align", {}, timeout=120)


def resegment(project_id: str, pause_thresh: float = 0.15) -> dict:
    return _request("POST", f"/api/projects/{project_id}/resegment", {"pause_thresh": pause_thresh})


def timeline(project_id: str) -> list[dict]:
    return bundle(project_id).get("timeline") or []


def get_prompts(project_id: str) -> dict:
    return _request("GET", f"/api/projects/{project_id}/prompts").get("prompts") or {}


def set_prompts(project_id: str, prompts: dict, replace: bool = True) -> dict:
    """prompts = {seg_id: {"prompt": "...", "narration": "...", "wardrobe": "?"}}"""
    return _request("POST", f"/api/projects/{project_id}/prompts", {
        "bulk": True,
        "replace": replace,
        "prompts": prompts,
    }, timeout=60)


def generate(prompt: str, aspect: str = "9:16", reference_urls: list[str] | None = None,
             mode: str = "new", engine: str = "auto") -> dict:
    """Submit an image-gen job.

    engine:
      - "auto"  (default) — Grok when reference_urls present, Flux-Dev otherwise.
                            Matches the wm-contact-sheet /api/generate route.
      - "flux"  — force Flux-Dev by blanking reference_urls. True 9:16 output via
                  the FLUX_IMAGE_SIZE map; trades character-identity anchoring for
                  aspect fidelity. Good for pure chart / stat-card frames.
      - "grok"  — force Grok by keeping reference_urls. Strong identity, but Grok
                  returns 1664×2496 (2:3) regardless of aspect hint; the renderer
                  center-crops to target.
    """
    refs = list(reference_urls or [])
    if engine == "flux":
        refs = []
    # engine="grok" requires at least one reference image. Caller is responsible.
    return _request("POST", "/api/generate", {
        "prompt": prompt,
        "aspect": aspect,
        "image_urls": refs,
        "mode": mode,
    }, timeout=60)


def generate_video(prompt: str, aspect: str = "9:16", duration: int = 5,
                   resolution: str = "720p") -> dict:
    """Submit a Seedance text-to-video job. Returns {request_id, status_url, response_url}."""
    return _request("POST", "/api/generate-video", {
        "prompt": prompt,
        "aspect": aspect,
        "duration": duration,
        "resolution": resolution,
    }, timeout=60)


def generate_status(status_url: str, response_url: str) -> dict:
    """Poll a FAL queue job. Returns {done: bool, image_url?: str, video_url?: str, ...}."""
    return _request("POST", "/api/generate-status", {
        "status_url": status_url,
        "response_url": response_url,
    }, timeout=30)


def verify_aspect(image_url: str, target_aspect: str, tol: float = 0.20) -> dict:
    """Fetch image, compute natural w/h ratio, compare to target.

    Returns {ok: bool, got: float, want: float, size: [w, h], delta: float}.
    tol=0.20 is loose enough to accept Grok's 2:3 output against a 9:16 target
    (actual delta ~18.6%), but tight enough to reject landscape-in-portrait
    (delta ~50%+). Pass tol=0.03 for a strict same-aspect check.
    """
    from urllib.request import urlopen
    import io
    try:
        from PIL import Image  # type: ignore
    except Exception:
        return {"ok": True, "got": 0.0, "want": 0.0, "size": [0, 0], "delta": 0.0,
                "reason": "pil_unavailable_skipped"}
    ratios = {"16:9": 16/9, "9:16": 9/16, "1:1": 1.0, "4:5": 4/5}
    want = ratios.get(target_aspect, 0)
    if not want:
        return {"ok": True, "got": 0.0, "want": 0.0, "size": [0, 0], "delta": 0.0,
                "reason": "unknown_aspect_skipped"}
    try:
        with urlopen(image_url, timeout=15) as r:
            img = Image.open(io.BytesIO(r.read()))
            w, h = img.size
    except Exception as e:
        return {"ok": False, "got": 0.0, "want": want, "size": [0, 0], "delta": 1.0,
                "reason": f"fetch_failed: {e}"}
    got = w / h if h else 0
    delta = abs(got - want) / want
    return {"ok": delta <= tol, "got": got, "want": want, "size": [w, h], "delta": delta}


def patch_segment_flag(project_id: str, seg_id: str, updates: dict) -> dict:
    """PATCH one segment's metadata (e.g. is_video=True)."""
    return _request("PATCH", f"/api/projects/{project_id}/frames/{seg_id}", updates)


def patch_frame(project_id: str, seg_id: str, frame_url: str, aspect: str | None = None) -> dict:
    """Patch a segment's frame_url (and optionally aspect).

    The wm-contact-sheet PATCH route only persists frame_url and silently
    drops aspect. To stamp aspect on the segment we have to call PUT
    instead, which accepts {image_url, aspect}. So:
      - aspect supplied -> PUT with image_url + aspect (load-bearing for 9:16)
      - aspect omitted  -> PATCH with frame_url (lightweight rewrite path)
    """
    if aspect:
        return _request("PUT", f"/api/projects/{project_id}/frames/{seg_id}",
                        {"image_url": frame_url, "aspect": aspect})
    return _request("PATCH", f"/api/projects/{project_id}/frames/{seg_id}",
                    {"frame_url": frame_url})


def batch_patch_frames(project_id: str, updates: list[dict]) -> dict:
    return _request("POST", f"/api/projects/{project_id}/frames/batch-patch",
                    {"updates": updates}, timeout=60)


def qa_white_border(image_url: str) -> dict:
    """POST /api/qa/white-border. Returns {has_border, reason, raw_preview}."""
    return _request("POST", "/api/qa/white-border", {"image_url": image_url}, timeout=60)


def render(project_id: str, profile: str = "default") -> dict:
    return _request("POST", "/api/generate-video",
                    {"project_id": project_id, "profile": profile}, timeout=30)


def upload_youtube(project_id: str, meta: dict) -> dict:
    return _request("POST", f"/api/projects/{project_id}/upload-youtube", meta, timeout=300)


def signed_upload_url(project_id: str) -> dict:
    return _request("POST", f"/api/projects/{project_id}/upload-voiceover/signed-url", {})


def finalize_voiceover_upload(project_id: str, mime: str, bytes_: int) -> dict:
    return _request("POST", f"/api/projects/{project_id}/upload-voiceover",
                    {"uploaded": True, "mime": mime, "bytes": bytes_})


# ---- CLI -----------------------------------------------------------------

def _main():
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="cmd", required=True)

    sub.add_parser("list")

    b = sub.add_parser("bundle"); b.add_argument("--project", required=True)

    pv = sub.add_parser("provision")
    pv.add_argument("--series-id", required=True)
    pv.add_argument("--series-title", default="")
    pv.add_argument("--episode-num", type=int, required=True)
    pv.add_argument("--title", required=True)
    pv.add_argument("--aspect", default="9:16")
    pv.add_argument("--voice-id", required=False, default="")
    pv.add_argument("--voice-name", default="")

    us = sub.add_parser("upload-script")
    us.add_argument("--project", required=True)
    us.add_argument("--script-file", required=True)

    sp = sub.add_parser("set-prompts")
    sp.add_argument("--project", required=True)
    sp.add_argument("--prompts-json", required=True)
    sp.add_argument("--no-replace", action="store_true")

    for cmd in ("tts", "transcribe", "align"):
        s = sub.add_parser(cmd); s.add_argument("--project", required=True)

    rs = sub.add_parser("resegment")
    rs.add_argument("--project", required=True)
    rs.add_argument("--pause-thresh", type=float, default=0.15)

    pf = sub.add_parser("patch-frame")
    pf.add_argument("--project", required=True)
    pf.add_argument("--seg", required=True)
    pf.add_argument("--url", required=True)
    pf.add_argument("--aspect", default=None)

    pm = sub.add_parser("patch-meta")
    pm.add_argument("--project", required=True)
    pm.add_argument("--json", required=True)

    args = p.parse_args()

    if args.cmd == "list":
        for pr in list_projects():
            print(f"{pr['id']}\t{pr.get('aspect', '?')}\t{pr.get('title', '')}")
    elif args.cmd == "bundle":
        print(json.dumps(bundle(args.project), indent=2))
    elif args.cmd == "provision":
        if args.series_title:
            create_series(args.series_id, args.series_title)
        ep = create_episode(args.series_id, args.episode_num, args.title, args.aspect)
        pid = ep.get("project_id") or ep.get("id") or ep.get("episode", {}).get("id")
        if not pid:
            print(f"WARN: could not find project_id in response: {ep}", file=sys.stderr)
            print(json.dumps(ep, indent=2))
            sys.exit(1)
        patch_meta(pid, {"aspect": args.aspect})
        if args.voice_id:
            set_voice(pid, args.voice_id, args.voice_name)
        print(json.dumps({"project_id": pid, "aspect": args.aspect}, indent=2))
    elif args.cmd == "upload-script":
        text = Path(args.script_file).read_text()
        print(json.dumps(upload_script(args.project, text), indent=2))
    elif args.cmd == "set-prompts":
        data = json.loads(Path(args.prompts_json).read_text())
        print(json.dumps(set_prompts(args.project, data, replace=not args.no_replace), indent=2))
    elif args.cmd == "tts":
        print(json.dumps(tts(args.project), indent=2))
    elif args.cmd == "transcribe":
        print(json.dumps(transcribe(args.project), indent=2))
    elif args.cmd == "align":
        print(json.dumps(align(args.project), indent=2))
    elif args.cmd == "resegment":
        print(json.dumps(resegment(args.project, args.pause_thresh), indent=2))
    elif args.cmd == "patch-frame":
        print(json.dumps(patch_frame(args.project, args.seg, args.url, args.aspect), indent=2))
    elif args.cmd == "patch-meta":
        print(json.dumps(patch_meta(args.project, json.loads(args.json)), indent=2))


if __name__ == "__main__":
    _main()
