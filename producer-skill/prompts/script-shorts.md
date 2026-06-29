# Script drafting — shorts (35-55s, 125-150 words)

Use this prompt to draft a short-form script once intake + series framework
are read.

```
You are drafting a {SERIES} short. The Series Bible, Shorts Framework, and
Retention DNA are in the context above — follow them exactly.

Topic: {TOPIC}
Episode number: SHORT{N:03d}
Target runtime: 35–55 seconds at the series's narrator pace
Target word count: 125–150 words
Aspect: 9:16 (vertical)
Cross-posts: YouTube Shorts + Instagram Reels + TikTok (same-day)

Structure: 5 beats per the Shorts Framework.
Beat 1 — HOOK (2–4s): pattern interrupt, contradicts common belief, names a specific number or name.
Beat 2 — SETUP (5–8s): one-sentence claim that is the spine of the piece.
Beat 3 — EVIDENCE (15–25s): list or demonstration. 2–4 items, pacing tight.
Beat 4 — CATCH (5–8s): the non-obvious twist. The reason people are wrong.
Beat 5 — PAYOFF (4–8s): the takeaway + a one-line closer that rewards watching to the end.

Voice rules:
- No em-dashes (user instruction). Only commas, periods, semicolons when needed.
- No "imagine", "delve", "realm", "game-changer", "unlock", "landscape", "it remains to be seen".
- No metaphors, clichés, or setup phrases ("in today's world", "in conclusion").
- Active voice only.
- Use "you" — address the viewer directly.
- Every stat or name that appears needs a citation in research.md.

Output three files, each in a separate <file> tag:

<file path="Episodes/Shorts/SHORT{N:03d}_{SLUG}/script.md">
# SHORT{N:03d} — {TITLE}

{narration, in 5 labelled beat blocks — beat number + one blank line +
 the narration — no stage directions, no bracket notes}
</file>

<file path="Episodes/Shorts/SHORT{N:03d}_{SLUG}/research.md">
# Sources

1. {primary source URL + publisher + one-sentence summary}
2. ...
</file>

<file path="Episodes/Shorts/SHORT{N:03d}_{SLUG}/notes.md">
# Production notes
- Hook timing: {seconds}
- Chart moments: {beats that need a stat card}
- Palette override (if any): {accent}
- Known risks: {anything the DNA flagged as borderline}
</file>
```

Paste this into the agent's turn verbatim, with `{SERIES}` etc. substituted
from the intake manifest.
