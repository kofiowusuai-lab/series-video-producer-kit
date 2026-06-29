#!/usr/bin/env python3
"""Convert a hand-authored Constant Domination prompts.md into the JSON
format the wm-contact-sheet skill expects, plus a sidecar refs.json with
per-segment image_urls.

Maps 6-7 visual beats across the project's existing timeline (typically
20-21 VO_xxx segments produced by TTS+transcription). Segments are
assigned to beats by linear progression: beat N covers segments
[floor(N * total/beats), floor((N+1) * total/beats)).

Side-effect: uploads referenced local image files to FAL storage and
substitutes the returned HTTPS URLs into the refs map. This is what the
wm-contact-sheet /api/generate route needs to pass to xai/grok-imagine.

Usage:
  python build_prompts_json.py \\
    --project constant_domination__short001_voicemail_jake_v2 \\
    --prompts-md "./series/Episodes/Shorts/SHORT001_voicemail_jake_v2/prompts.md" \\
    --series-root "./series/Constant Domination" \\
    --out /tmp/v3_prompts.json \\
    --refs-out /tmp/v3_refs.json
"""
from __future__ import annotations
import argparse, json, os, re, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import api  # noqa: E402

os.environ.setdefault("FAL_KEY", os.environ.get("FAL_API_KEY", ""))


def parse_beats(prompts_md_path: Path) -> list[dict]:
    """Parse prompts.md into a list of beat dicts.

    Format expected (matches the prompts.md I author for CD shorts):
      ## Beat N — <role> (~Ns) · <title>
      - **Refs:** `path1`, `path2` ...
      - **Ken Burns:** zoom_in:medium
      **Prompt:**
      <prompt body>
      ---

    Returns list of dicts:
      {
        "beat_num": int,
        "title": str,           # e.g. "the arrival" (Phase 10b — for beats.json)
        "role": str,            # Hook | Weight | Pivot | Echo
        "refs_local": [str],
        "ken_burns": str,       # e.g. "zoom_in:medium"
        "prompt": str,
      }
    """
    text = prompts_md_path.read_text()
    # Split on beat headers — capture the header line for title/role parsing
    chunks = re.split(r"(?m)^(## Beat \d+[^\n]*)\n", text)
    # chunks pattern: ['preamble', 'header1', 'body1', 'header2', 'body2', ...]
    beats = []
    for i in range(1, len(chunks), 2):
        header = chunks[i]
        body = chunks[i + 1] if i + 1 < len(chunks) else ""
        # Parse header: "## Beat 1 — Hook (~6s) · the arrival"
        m_hdr = re.match(r"## Beat (\d+)\s*[—-]\s*(\w+)[^·]*·?\s*(.*)", header)
        beat_num = int(m_hdr.group(1)) if m_hdr else len(beats) + 1
        role = m_hdr.group(2).strip() if m_hdr else ""
        title = m_hdr.group(3).strip() if m_hdr else ""
        # Refs and ken-burns from the lead block (before **Prompt:**)
        lead = body.split("**Prompt:**")[0]
        refs = re.findall(r"`([^`]+\.jpg|[^`]+\.png)`", lead)
        m_kb = re.search(r"\*\*Ken Burns:\*\*\s*([a-z_]+:[a-z_]+)", lead)
        ken_burns = m_kb.group(1) if m_kb else ""
        # Prompt body (everything between **Prompt:** and the next ---)
        m = re.search(r"\*\*Prompt:\*\*\s*\n([\s\S]*?)(?:\n---|\Z)", body)
        prompt_body = m.group(1).strip() if m else ""
        prompt_body = re.sub(r"\s+", " ", prompt_body).strip()
        beats.append({
            "beat_num": beat_num,
            "role": role,
            "title": title,
            "refs_local": refs,
            "ken_burns": ken_burns,
            "prompt": prompt_body,
        })
    return beats


def upload_refs_to_fal(refs_local: list[str], series_root: Path,
                       cache: dict[str, str]) -> list[str]:
    """Resolve local ref paths to FAL storage URLs, caching uploads."""
    import fal_client
    urls = []
    for r in refs_local:
        # Resolve to absolute under series_root
        rel = r.strip()
        path = series_root / rel
        if not path.exists():
            print(f"  WARN ref not found: {path}", file=sys.stderr)
            continue
        cache_key = str(path)
        if cache_key in cache:
            urls.append(cache[cache_key])
            continue
        print(f"  uploading: {rel}")
        try:
            url = fal_client.upload_file(str(path))
            cache[cache_key] = url
            urls.append(url)
        except Exception as e:
            print(f"  ERROR upload {rel}: {e}", file=sys.stderr)
    return urls


def map_beats_to_segments(beats: list[dict], timeline: list[dict]) -> dict:
    """Linear-progression mapping: each beat covers a contiguous slice of
    segments. Returns {seg_id: beat_dict}."""
    n_beats = len(beats)
    n_segs = len(timeline)
    if n_beats == 0 or n_segs == 0:
        return {}
    out = {}
    for i, seg in enumerate(timeline):
        # Which beat covers segment i?
        beat_idx = min(int(i * n_beats / n_segs), n_beats - 1)
        out[seg["id"]] = {
            "seg_idx": i,
            "seg_start": seg.get("start"),
            "seg_end": seg.get("end"),
            "narration": seg.get("narration", ""),
            "beat": beats[beat_idx],
        }
    return out


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--project", required=True)
    p.add_argument("--prompts-md", required=True)
    p.add_argument("--series-root", required=True,
                   help="Path to the series folder e.g. '$1,000,000 Pipeline/Constant Domination'")
    p.add_argument("--out", required=True, help="Output prompts JSON path")
    p.add_argument("--refs-out", required=True, help="Output refs sidecar JSON path")
    p.add_argument("--beats-out", required=False, default=None,
                   help="Output beats.json sidecar (Phase 10b — for Codex QA gate)")
    args = p.parse_args()

    series_root = Path(args.series_root)
    prompts_md = Path(args.prompts_md)
    print(f"Project: {args.project}")
    print(f"Prompts md: {prompts_md}")

    beats = parse_beats(prompts_md)
    print(f"Parsed {len(beats)} beats")
    for b in beats:
        print(f"  Beat {b['beat_num']}: {len(b['refs_local'])} refs, prompt {len(b['prompt'])} chars")

    print(f"\nFetching timeline for {args.project}...")
    bundle = api.bundle(args.project)
    timeline = bundle.get("timeline") or []
    print(f"Timeline: {len(timeline)} segments")
    if not timeline:
        sys.exit(f"ERROR: no timeline for project {args.project}")

    print(f"\nUploading refs to FAL storage (cached per file)...")
    upload_cache: dict[str, str] = {}
    for b in beats:
        b["refs_urls"] = upload_refs_to_fal(b["refs_local"], series_root, upload_cache)
        print(f"  Beat {b['beat_num']}: {len(b['refs_urls'])} ref URLs ready")

    print(f"\nMapping beats to segments...")
    seg_to_beat = map_beats_to_segments(beats, timeline)

    prompts_out = {}
    refs_out = {}
    for sid, info in seg_to_beat.items():
        prompts_out[sid] = {
            "prompt": info["beat"]["prompt"],
            "narration": info["narration"],
        }
        refs_out[sid] = info["beat"]["refs_urls"]
        print(f"  {sid} ({info['seg_idx']:2d}, {info['seg_start']:.2f}s) → Beat {info['beat']['beat_num']} ({len(info['beat']['refs_urls'])} refs)")

    Path(args.out).write_text(json.dumps(prompts_out, indent=2))
    Path(args.refs_out).write_text(json.dumps(refs_out, indent=2))
    print(f"\nWrote: {args.out}")
    print(f"Wrote: {args.refs_out}")

    # Phase 10b — emit beats.json sidecar for the Codex QA gate.
    # Schema: list of beats with structural metadata so the gate has access
    # to what each beat IS supposed to depict (location, characters, props,
    # narration excerpt, ken_burns), not just the prompt body.
    if args.beats_out:
        # Group segments by beat
        beat_to_segs: dict[int, list[dict]] = {}
        for sid, info in seg_to_beat.items():
            beat_to_segs.setdefault(info["beat"]["beat_num"], []).append({
                "seg_id": sid,
                "seg_idx": info["seg_idx"],
                "seg_start": info["seg_start"],
                "seg_end": info["seg_end"],
                "narration": info["narration"],
            })

        def detect_assets(refs_local: list[str]) -> dict:
            """Tag refs by category — location plate / character ref / book."""
            location, characters, props = None, [], []
            for r in refs_local:
                low = r.lower()
                if "/locations/" in low and "clarity_books" in low:
                    props.append({"type": "clarity_books_book", "ref_local": r})
                elif "/locations/" in low and "_style_anchor" in low:
                    pass  # style anchor — not a location
                elif "/locations/" in low:
                    # Extract location slug (filename without aspect path)
                    slug = Path(r).stem
                    location = {"slug": slug, "ref_local": r}
                elif "/characters" in low:
                    name = Path(r).stem.strip()
                    characters.append({"name": name, "ref_local": r})
            return {"location": location, "characters": characters, "props": props}

        beats_out_data = []
        for b in beats:
            assets = detect_assets(b["refs_local"])
            segs = beat_to_segs.get(b["beat_num"], [])
            beats_out_data.append({
                "beat_num": b["beat_num"],
                "role": b.get("role", ""),
                "title": b.get("title", ""),
                "ken_burns": b.get("ken_burns", ""),
                "prompt_excerpt": b["prompt"][:240],
                "refs_local": b["refs_local"],
                "refs_urls": b.get("refs_urls", []),
                "location": assets["location"],
                "characters": assets["characters"],
                "props": assets["props"],
                "segments": segs,
                "narration_joined": " ".join(s["narration"].strip() for s in segs if s.get("narration")).strip(),
            })

        Path(args.beats_out).write_text(json.dumps({
            "project_id": args.project,
            "n_beats": len(beats_out_data),
            "n_segments": len(seg_to_beat),
            "beats": beats_out_data,
        }, indent=2))
        print(f"Wrote: {args.beats_out}")

    # Phase 5b gate: every segment must have at least one ref
    no_refs = [s for s, urls in refs_out.items() if not urls]
    if no_refs:
        print(f"\n  WARNING: {len(no_refs)} segments have zero refs — would route to "
              f"Flux Dev fallback and risk photoreal drift: {no_refs[:3]}",
              file=sys.stderr)


if __name__ == "__main__":
    main()
