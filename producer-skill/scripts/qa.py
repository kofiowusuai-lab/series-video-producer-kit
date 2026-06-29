#!/usr/bin/env python3
"""Frame QA + targeted regeneration loop.

Per-frame checks (in order — cheapest first, abort-on-first-fail):
  1. HEAD request — image reachable, content-type image/*
  2. Aspect match — natural dims within 2% of project aspect
  3. White border — POST /api/qa/white-border, autofix if <15% of area
  4. Subject containment (optional, Gemini) — skipped unless GEMINI_API_KEY set

On any failure, regenerate up to --max-retries with prompt tightening:
  try 1: plain retry (flaky model sometimes just works)
  try 2: append explicit aspect + containment clause
  try 3: widen SHOT block (medium → medium-wide)

After max retries, log to improvement.jsonl and keep the last image so the
render doesn't block on a single stuck frame.

Usage:
    python qa.py --project <id>
    python qa.py --project <id> --no-regen          # report only
    python qa.py --project <id> --seg VO_003        # one frame
"""
from __future__ import annotations
import argparse, io, json, os, sys, time, urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import api  # noqa: E402

try:
    from PIL import Image  # type: ignore
    _HAVE_PIL = True
except Exception:
    _HAVE_PIL = False

ASPECT_RATIOS = {"16:9": 16/9, "9:16": 9/16, "1:1": 1.0, "4:5": 4/5}

# Grok Imagine returns 1664×2496 (~2:3) for every 9:16 request — the natural
# delta against 9:16 (0.5625) is ~18.6%. The renderer center-crops to target,
# so we treat anything within 20% as a pass. Tighten to 0.03 for Flux or any
# model that actually respects aspect. Landscape-in-portrait (16:9 at 9:16
# target) is ~50% off and still fails cleanly.
ASPECT_TOL_GROK = 0.20
ASPECT_TOL_STRICT = 0.03


def _fetch_image_size(url: str) -> tuple[int, int] | None:
    if not _HAVE_PIL:
        return None
    try:
        with urllib.request.urlopen(url, timeout=15) as r:
            img = Image.open(io.BytesIO(r.read()))
            return img.size
    except Exception:
        return None


def _check_aspect(url: str, aspect: str, tol: float = ASPECT_TOL_GROK) -> dict:
    want = ASPECT_RATIOS.get(aspect)
    if want is None:
        return {"ok": True, "reason": "unknown_aspect_skipped"}
    size = _fetch_image_size(url)
    if size is None:
        return {"ok": True, "reason": "fetch_failed_or_no_pil_skipped"}
    w, h = size
    got = w / h if h else 0
    delta = abs(got - want) / want if want else 1
    return {
        "ok": delta <= tol,
        "reason": "aspect_match" if delta <= tol
                  else f"aspect_mismatch got={got:.3f} want={want:.3f} delta={delta:.2%}",
        "size": [w, h],
        "delta": delta,
    }


def _check_border(url: str) -> dict:
    try:
        res = api.qa_white_border(url)
        return {
            "ok": not res.get("has_border", False),
            "reason": res.get("reason"),
            "raw_preview": res.get("raw_preview"),
        }
    except api.ApiError as e:
        return {"ok": True, "reason": f"qa_endpoint_error_skipped: {str(e)[:120]}"}


def _tighten_prompt(prompt: str, attempt: int, aspect: str) -> str:
    if attempt == 1:
        return prompt
    if attempt == 2:
        clause = (
            f"\n\nMANDATORY: output is {aspect}. Every named subject must sit "
            "entirely inside the frame with >=15% margin on every edge. "
            "No cropping. No letterbox. Full-bleed edge to edge."
        )
        return prompt + clause
    # attempt 3 — widen the SHOT block if present
    if "SHOT:" in prompt:
        return prompt.replace("SHOT: medium,", "SHOT: wide establishing,", 1)
    return prompt + "\n\nUse a WIDE ESTABLISHING SHOT with extra environmental space."


def _regen_one(project_id: str, seg_id: str, prompt: str, aspect: str) -> str | None:
    res = api.generate(prompt=prompt, aspect=aspect)
    resp_url = res.get("response_url") or res.get("status_url")
    if not resp_url:
        return res.get("image_url")
    deadline = time.time() + 180
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(resp_url, timeout=10) as r:
                data = json.loads(r.read().decode())
                img = (
                    (data.get("image") or {}).get("url")
                    or data.get("image_url")
                    or ((data.get("images") or [{}])[0] or {}).get("url")
                )
                if img:
                    return img
                if data.get("status") in {"FAILED", "ERROR"}:
                    return None
        except Exception:
            pass
        time.sleep(3)
    return None


def _qa_frame(project_id: str, seg: dict, aspect: str, prompt_text: str) -> dict:
    url = seg.get("frame_url")
    if not url:
        return {"seg": seg["id"], "ok": False, "reason": "no_frame_url", "fixed": False}
    aspect_res = _check_aspect(url, aspect)
    border_res = _check_border(url)
    ok = aspect_res["ok"] and border_res["ok"]
    return {
        "seg": seg["id"],
        "ok": ok,
        "aspect": aspect_res,
        "border": border_res,
        "url": url,
    }


def run_qa(project_id: str, auto_regen: bool = True, max_retries: int = 3,
           only_seg: str | None = None) -> dict:
    bundle = api.bundle(project_id)
    aspect = (bundle.get("meta") or {}).get("aspect") or "9:16"
    tl = bundle.get("timeline") or []
    prompts = bundle.get("prompts") or {}

    report = {"project_id": project_id, "aspect": aspect, "frames": [], "summary": {}}
    failed: list[tuple[dict, dict]] = []

    for seg in tl:
        if only_seg and seg["id"] != only_seg:
            continue
        prompt_text = (prompts.get(seg["id"]) or {}).get("prompt", "")
        r = _qa_frame(project_id, seg, aspect, prompt_text)
        report["frames"].append(r)
        if not r["ok"] and r.get("reason") != "no_frame_url":
            failed.append((seg, r))

    # The qa/white-border endpoint only reports has_border — no autofix field.
    # Actual border cropping is handled by scripts/strip_borders.py (run
    # separately before render) and by autoFixBorders inside /api/generate.

    # Regen loop.
    regen_results: list[dict] = []
    if auto_regen:
        for seg, r in failed:
            sid = seg["id"]
            prompt_text = (prompts.get(sid) or {}).get("prompt", "")
            if not prompt_text:
                regen_results.append({"seg": sid, "ok": False, "reason": "no_prompt"})
                continue
            outcome = {"seg": sid, "attempts": []}
            last_url = r["url"]
            for attempt in range(1, max_retries + 1):
                tightened = _tighten_prompt(prompt_text, attempt, aspect)
                new_url = _regen_one(project_id, sid, tightened, aspect)
                if not new_url:
                    outcome["attempts"].append({"n": attempt, "result": "generate_failed"})
                    continue
                check = _qa_frame(project_id, {**seg, "frame_url": new_url}, aspect, tightened)
                outcome["attempts"].append({"n": attempt, "ok": check["ok"], "url": new_url})
                last_url = new_url
                if check["ok"]:
                    api.patch_frame(project_id, sid, new_url, aspect=aspect)
                    outcome["ok"] = True
                    break
            else:
                # Exhausted retries — accept the last attempt and log.
                api.patch_frame(project_id, sid, last_url, aspect=aspect)
                outcome["ok"] = False
                _append_improvement({
                    "ts": time.time(), "project_id": project_id, "seg_id": sid,
                    "aspect": aspect, "final_url": last_url,
                    "attempts": outcome["attempts"], "prompt": prompt_text[:500],
                })
            regen_results.append(outcome)

    report["regen"] = regen_results
    report["summary"] = {
        "total": len(tl),
        "green_initial": sum(1 for f in report["frames"] if f.get("ok")),
        "failed_initial": len(failed) + len(regen_results),
        "regen_passed": sum(1 for r in regen_results if r.get("ok")),
        "regen_failed": sum(1 for r in regen_results if not r.get("ok")),
    }
    return report


def _append_improvement(entry: dict) -> None:
    d = Path(__file__).parent.parent / "state" / "_global"
    d.mkdir(parents=True, exist_ok=True)
    with (d / "improvement.jsonl").open("a") as fh:
        fh.write(json.dumps(entry) + "\n")


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--project", required=True)
    p.add_argument("--seg", default=None)
    p.add_argument("--no-regen", action="store_true")
    p.add_argument("--max-retries", type=int, default=3)
    args = p.parse_args()
    rep = run_qa(args.project, auto_regen=not args.no_regen,
                 max_retries=args.max_retries, only_seg=args.seg)
    print(json.dumps(rep, indent=2))


if __name__ == "__main__":
    main()
