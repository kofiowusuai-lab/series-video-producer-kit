# Per-segment prompt drafting — 7-block template

Use this prompt to draft all frame prompts for a project at once. Call after
stage 7 (align + resegment) when the timeline is final.

```
You are drafting one 7-block frame prompt per timeline segment for {SERIES}
{KIND} {PROJECT_ID}. Output a single JSON file the shape:

  {"VO_000": {"prompt": "<7-block string>", "narration": "<verbatim>"},
   "VO_001": {"prompt": "...", "narration": "..."}, ...}

Timeline segments:
{TIMELINE_JSON}

Rules, in order of enforcement:

1. 7 blocks per prompt, in this order, always:
   SCENE / SHOT / HOST / CAST / STAGE / STYLE / MOTION
2. SHOT block must name the project aspect ({ASPECT}) explicitly and pick a
   size. Default SIZE for shorts: medium; for long-form: wide-medium.
3. HOST block: paste the series short-form identity card (see
   reference/prompt-patterns.md for the verbatim text per series). Pick ONE
   pose from the 6-pose taxonomy.
4. CAST: none unless the narration names a character. One character max per
   frame — split two-character beats into two consecutive segments.
5. STAGE: pick a concrete anchor prop + immediate surround + lighting cue +
   one palette accent. No generic "office" — be specific (e.g. "stack of
   unpaid invoices on a kitchen counter, 7am cyan dawn light, amber kettle
   glowing").
6. STYLE: paste the series STYLE override verbatim from
   reference/prompt-patterns.md, then append the aspect clause for {ASPECT}
   (see prompt-patterns.md "Aspect clause" section).
7. MOTION: pick ONE of zoom_in, zoom_out, pan_right, pan_left, pan_up,
   pan_down, push_in, pull_back + intensity (slow / medium / fast).

Beat-to-visual mapping heuristics:
- Hook line → zoom_in:fast on a strong visual anchor (stat card, object).
- Setup claim → pan_right:medium, introducing the environment.
- Evidence items → zoom_in:medium per item; pan between when contrasting.
- Catch / twist → push_in:medium on the REASON the viewer is wrong.
- Payoff → zoom_out:slow for scope OR pull_back:medium for release.

Failure patterns to avoid (these are tracked in improvement.jsonl):
- Two subjects in one frame — split.
- Close-up stick-figure face — dot-eyes look creepy close. Medium-wide only.
- Text inside the frame that isn't a labelled stat card.
- White studio backdrop leaking in from the character ref.
- Landscape composition on a 9:16 frame (flank-left-flank-right subjects).
- Subject touching any frame edge.

Improvement memory (apply these upfront — derived from last 20 log entries
for this series):
{APPLIED_LESSONS}

Return ONLY the JSON object, no preamble. Segments must cover every VO id
in the timeline input.
```

The orchestrator passes `{APPLIED_LESSONS}` in by grepping improvement.jsonl
for `"series": "{SERIES}"` over the last 30 days, counting failure_mode, and
distilling 2-3 bullets.
