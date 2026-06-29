# QA rules — frame checks + regeneration heuristics

Two passes per episode. The cheap pass catches the obvious; the vision pass is the gate before render.

## Pass 1 — `scripts/qa.py` (cheap, no LLM)

Reachability + aspect sanity + white-border endpoint ping. Run with `--no-regen` — the cheap pass only reports. The vision pass owns regeneration.

Checks:

1. **Reachability.** GET the `frame_url`, expect 2xx + `image/*` content-type.
2. **Aspect match.** Pixel w/h within tolerance of project aspect.
   - Default tolerance **0.20** (Grok's 2:3 native output ~18.6% off 9:16 — acceptable, renderer center-crops).
   - Pass `--strict-aspect` to tighten to 0.03 for Flux-generated frames that should match exactly.
3. **No white/cream matte.** `/api/qa/white-border` returns `has_border: false`. Payload key is `image_url` (not `frame_url`).

When a check fails, log it — don't block. Pass 2 will decide the fix.

## Pass 2 — `scripts/vision_qa.py` (Claude vision review loop)

Architectural inspiration: `github.com/hamelsmu/claude-review-loop` — the fail-open dogma and markdown-feedback pattern are copied; the mechanism is one Anthropic API call per iteration rather than a Codex multi-agent dance.

Every still frame is graded by Claude Sonnet 4.6 with vision + a structured tool-use contract.

### Checklist (the tool's `input_schema`)

| Check | Kind | Rule |
|---|---|---|
| `aspect_match` | **hard gate** | Image's pixel w:h matches project aspect within 20%. Landscape in a portrait slot is a hard fail. |
| `no_outer_matte` | **hard gate** | No paper matte, polaroid border, or white frame around the scene. Scene bleeds to every edge. |
| `no_face_dots` | **hard gate** | Finance Bro's face is smooth white. No stippling, freckles, dot-shading, or speckle-texture around mouth or cheeks. |
| `full_bleed` | soft | Composition reaches all 4 edges. No internal letterbox. |
| `subject_contained` | soft | Every named subject fully inside the frame with ≥10% Ken Burns margin. |
| `style_on_model` | soft | Midnight-navy + electric-blue palette, editorial illustration, stick-figure host in charcoal suit + electric-blue tie. Not cartoonish, not photoreal, not cel-shaded anime. |
| `caption_safe_zone` | soft | Bottom ~20% uncluttered so burned captions stay legible. |

`overall_pass` is true only when **every hard gate passes**. Soft fails return `overall_pass: true` but still emit notes.

### Loop behaviour

```
for each frame:
    for attempt in 1..3:
        call report_frame_qa via Claude vision
        if overall_pass: break
        apply fix_deltas to prompt
        switch engine per recommend_engine hint
        regen via api.generate / api.generate_video
    log to improvement.jsonl
    patch final frame_url on timeline
```

`fix_deltas` are surgical — each is a single imperative appended to the prompt ("append to STYLE: no outer paper matte, edge-to-edge bleed"). Do not rewrite the whole prompt. `recommend_engine` is one of `keep | switch_to_flux | switch_to_grok` — the reviewer routes aspect-failures to Flux (which respects the 9:16 preset) and identity-failures back to Grok.

### Budget

Default `--max-usd 0.50` per episode. The Sonnet 4.6 system prompt + checklist is cached 5-minute ephemeral, so after the first frame each review reuses the cached prefix at ~1/10th the cost. Typical run: ~$0.10–0.20 for a 17-frame short with 1.5 average iterations.

### Fail-open

If `ANTHROPIC_API_KEY` is missing, if the API 5xx's, if Claude times out, if the tool-use response is malformed — **log and accept the current frame**. A broken reviewer must never block the render. This is non-negotiable (hamelsmu/claude-review-loop dogma).

## Pre-render border scrub — `scripts/strip_borders.py`

Between the vision loop and the render, run `strip_borders.py` to catch frames where the reviewer passed on a subtle paper matte. PIL walks the outer rows/columns looking for contiguous near-white (or paper-tone `#efe9dd`) pixels, computes the content bounding box, and reuploads the cropped frame if the crop trims >2% of area. Skips any image whose detected bbox covers <50% of the frame (suspect — refuse to crop).

## Improvement heuristics (derived from improvement.jsonl)

Before starting a new episode, the agent should grep improvement.jsonl for the series and apply the 3 most common lessons as prompt modifiers up-front:

- **"aspect_mismatch" count ≥ 3** → switch default engine to Flux for that aspect.
- **"outer_matte" count ≥ 3** → prepend an explicit `no outer matte, no paper frame, edge-to-edge bleed` clause on every SCENE block for that series.
- **"face_dots" count ≥ 3** → re-check Identity Card for any hint of "stippling / shading / 5-o'clock shadow"; delete.
- **"cropped_subject" count ≥ 3** → always use `SHOT: wide establishing,` for that series.
- **"two_characters"** → when drafting, pre-split multi-character beats into consecutive single-character frames.

## Rendering-time QA

After `scripts/render.py` finishes:

- Duration within ±3% of the sum of segment durations + the prepended Seedance intro.
- Captions present on every segment (when enabled for the series).
- Final frame and a mid-timeline sample both pass `/api/qa/white-border`.
- Total duration < 60.0s for shorts — warn but do not silently `atempo`-hack.

If any fail, re-run only the failing segments via `vision_qa.py --seg <id>`, re-render.

## Manual escalation triggers

Stop and ask the user (don't auto-proceed) when:

- ≥20% of frames failed `overall_pass` after 3 iterations.
- Vision review cost crossed the `--max-usd` cap on more than one episode in a week (signal: prompt drift or reviewer too strict).
- Series state.md marks this episode as "blocked" or "needs approval".
- Retention DNA rules conflict with the chosen topic/angle.
