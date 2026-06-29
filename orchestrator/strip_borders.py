#!/usr/bin/env python3
"""Strip outer near-white / paper-tone mattes from generated frames.

Grok occasionally bakes a polaroid-style paper frame into the image, and
autoFixBorders (the app-side helper) only trips on >15% area margins. This
script uses a finer row/column-scan over the actual pixels to find the
bounding box of "scene content" and re-uploads the cropped frame.

Usage:
    python strip_borders.py --project <id>
    python strip_borders.py --project <id> --dry-run
    python strip_borders.py --project <id> --seg VO_005

Dependencies: PIL (Pillow). Re-upload path: POST /api/projects/{id}/frames/{seg}
with {image_url | data_url} — mirrors how the app persists edited frames.
"""
from __future__ import annotations
import argparse, base64, io, json, sys, urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import api  # noqa: E402

try:
    from PIL import Image  # type: ignore
except Exception:
    print("Pillow required. pip install Pillow", file=sys.stderr)
    sys.exit(2)

# Direct row/column edge-walk. A row counts as "border" when ≥90% of its
# pixels are near-white. We walk inward from each edge and stop at the first
# non-border row/column. Much cleaner than the per-pixel sampling heuristic —
# doesn't get confused by interior bright highlights (cyan shafts, white
# columns) because those don't form full-row white bands.
def _is_whitish(rgb):
    r, g, b = rgb
    # White or paper-cream (#efe9dd, #f2efe6).
    return (r > 240 and g > 235 and b > 225) or (r > 228 and g > 225 and b > 210 and r >= g >= b)

# Skip if crop would trim less than this — already clean.
MIN_CROP_FRAC = 0.012
# No max: real mattes can be 15-20% of area and we want to strip them all.


def _content_bbox(img: "Image.Image") -> tuple[int, int, int, int] | None:
    """Return (left, top, right, bottom) of non-border content.

    Walk inward from each edge. A row/column counts as "border" when ≥90%
    of its pixels are near-white. Stop at the first non-border row/column.
    Cap the walk at 25% of that dimension — a real matte never exceeds that.
    """
    im = img.convert("RGB")
    w, h = im.size
    px = im.load()
    THRESH = 0.80  # row must be this fraction whitish to count as border
    MAX_WALK = 0.25  # never walk past 25% of the dimension
    TOLERATE = 3  # allow up to this many sub-threshold rows inside the matte
                  # (anti-aliasing and subpixel noise dip below THRESH briefly)

    def _row_is_border(y):
        hits = sum(1 for x in range(w) if _is_whitish(px[x, y]))
        return hits >= w * THRESH

    def _col_is_border(x):
        hits = sum(1 for y in range(h) if _is_whitish(px[x, y]))
        return hits >= h * THRESH

    def _walk(is_border, start, end, step):
        """Walk from start toward end in step increments. Stop when we've
        seen >TOLERATE consecutive non-border slices. Return the last border
        position (exclusive of the stopping slice)."""
        cur = start
        last_border = start
        gap = 0
        while cur != end:
            if is_border(cur):
                last_border = cur
                gap = 0
            else:
                gap += 1
                if gap > TOLERATE:
                    return last_border + step  # one past last border
            cur += step
        return last_border + step

    lim_t = int(h * MAX_WALK)
    top = _walk(_row_is_border, 0, lim_t, 1) if _row_is_border(0) else 0
    lim_b = int(h * (1 - MAX_WALK))
    bottom_walk = _walk(_row_is_border, h - 1, lim_b, -1) if _row_is_border(h - 1) else h - 1
    bottom = bottom_walk
    lim_l = int(w * MAX_WALK)
    left = _walk(_col_is_border, 0, lim_l, 1) if _col_is_border(0) else 0
    lim_r = int(w * (1 - MAX_WALK))
    right_walk = _walk(_col_is_border, w - 1, lim_r, -1) if _col_is_border(w - 1) else w - 1
    right = right_walk

    if right - left < w * 0.5 or bottom - top < h * 0.5:
        return None  # suspect
    return (left, top, right + 1, bottom + 1)


def _download(url: str) -> bytes:
    with urllib.request.urlopen(url, timeout=20) as r:
        return r.read()


def _strip_one(seg_id: str, frame_url: str, aspect: str, dry_run: bool,
               project_id: str) -> dict:
    try:
        raw = _download(frame_url)
    except Exception as e:
        return {"seg": seg_id, "ok": False, "reason": f"download_failed: {e}"}
    img = Image.open(io.BytesIO(raw))
    orig_w, orig_h = img.size
    bbox = _content_bbox(img)
    if bbox is None:
        return {"seg": seg_id, "ok": True, "action": "skip_suspect_bbox"}
    l, t, r, b = bbox
    crop_frac = 1 - ((r - l) * (b - t)) / (orig_w * orig_h)
    if crop_frac < MIN_CROP_FRAC:
        return {"seg": seg_id, "ok": True, "action": "skip_below_threshold",
                "crop_frac": round(crop_frac, 4)}
    cropped = img.crop(bbox)
    if dry_run:
        return {"seg": seg_id, "ok": True, "action": "would_crop",
                "bbox": bbox, "crop_frac": round(crop_frac, 4),
                "new_size": cropped.size}

    # Re-upload as data_url so the app writes a new Supabase object and
    # updates the timeline. Matches the paste path in frames/[seg]/route.ts.
    buf = io.BytesIO()
    cropped.save(buf, format="JPEG", quality=92)
    data_url = "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode()
    try:
        resp = api._request("PUT", f"/api/projects/{project_id}/frames/{seg_id}",
                            {"data_url": data_url, "aspect": aspect}, timeout=60)
        new_url = resp.get("frame_url") or resp.get("image_url")
    except api.ApiError as e:
        return {"seg": seg_id, "ok": False, "reason": f"upload_failed: {e}"}
    return {"seg": seg_id, "ok": True, "action": "cropped_and_uploaded",
            "bbox": bbox, "crop_frac": round(crop_frac, 4),
            "new_size": cropped.size, "new_url": new_url}


def run(project_id: str, only_seg: str | None = None, dry_run: bool = False) -> dict:
    bundle = api.bundle(project_id)
    aspect = (bundle.get("meta") or {}).get("aspect") or "9:16"
    tl = bundle.get("timeline") or []
    results = []
    for seg in tl:
        sid = seg.get("id")
        if only_seg and sid != only_seg:
            continue
        url = seg.get("frame_url")
        if not url:
            results.append({"seg": sid, "ok": True, "action": "skip_no_frame"})
            continue
        results.append(_strip_one(sid, url, aspect, dry_run, project_id))
    summary = {
        "project_id": project_id, "aspect": aspect, "dry_run": dry_run,
        "total": len(results),
        "cropped": sum(1 for r in results if r.get("action") == "cropped_and_uploaded"),
        "would_crop": sum(1 for r in results if r.get("action") == "would_crop"),
        "skipped": sum(1 for r in results if r.get("action", "").startswith("skip")),
        "failed": sum(1 for r in results if not r.get("ok")),
    }
    return {"summary": summary, "results": results}


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--project", required=True)
    p.add_argument("--seg", default=None)
    p.add_argument("--dry-run", action="store_true")
    args = p.parse_args()
    out = run(args.project, only_seg=args.seg, dry_run=args.dry_run)
    print(json.dumps(out, indent=2))


if __name__ == "__main__":
    main()
