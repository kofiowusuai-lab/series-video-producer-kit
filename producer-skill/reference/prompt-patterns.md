# Prompt patterns — the 7-block template + series STYLE overrides

Every frame prompt is seven blocks, in this order, always:

```
SCENE:   <one present-tense sentence describing the moment>.
SHOT:    <size: wide / medium-wide / medium / close>, <angle>, cinematic <aspect> aspect.
HOST:    <host identity card — long or short form per series> — in <POSE> pose,
         positioned <centre-left / centre / centre-right>, occupying 40–65% of
         frame height, head clear of every edge.
CAST:    <one character OR stat-card / prop anchor> OR none.
STAGE:   <environment: anchor prop + immediate surround + lighting cue + one
         palette accent>.
STYLE:   <SERIES STYLE OVERRIDE verbatim — see below>. Episode palette: <…>.
MOTION:  <ken_burns_token>:<intensity>. zoom_in for reveals, pan_right for
         transitions, zoom_out for payoff.
```

Hard rules:
- 7 blocks, that order, always.
- 1 CAST entry max — 2 characters → split into 2 frames.
- No text inside the frame unless the frame IS a chart / stat card.
- Never "text-free image" and "stat card" in the same prompt.
- Max 3 reference images: Host PNG → Location plate (if any) → optional style plate.

## STYLE overrides (paste verbatim into STYLE block)

### CEOANIMATED
```
Cinematic 2D cel-shaded anime illustration, clean black line art, flat colors
with painterly shading, realistic almond eyes (NOT chibi), adult slim
proportions, noir / neon / chiaroscuro lighting, painterly illustrated
background consistent with the character style. Full-bleed, edge to edge.
No Pixar 3D, no photoreal, no chibi, no Disney, no Simpsons.
```

### Dr Stickman Reid
```
Warm storybook illustration on cream paper with sage and amber accents, sharp
black ink stick-figure in the foreground, soft watercolor wash backgrounds,
subtle film grain, full-bleed. No cel-shaded anime, no 3D, no photoreal, no
dark noir palette, no crypto-bro cliches.
```

### Constantly Unemployed
```
Deadpan Saitama-coded comic halftone on bright paper, bold black ink
stick-figure Kody, exaggerated round head, minimalist backgrounds with one
bright color-pop accent per frame, halftone dot shading, full-bleed.
No cel-shaded anime, no 3D, no photoreal, no noir.
```

### Constant Domination
```
Prestige-drama 2D illustration — sharp black ink line art, high-contrast
chiaroscuro, noir palette with one warm amber accent per frame, cinematic
wide composition, textured paper undertone, subtle film grain, full-bleed.
No chibi, no Pixar, no photoreal, no crypto-bro cliches, no bright daylight.
```

### Finance Bro
```
Clean editorial illustration, stick-figure host in sharp black ink on a
textured paper base, subtle dramatic lighting from directional fill, muted
midnight-navy and charcoal environments with an electric-blue glow accent and
selective gold highlights for emphasis, subtle film grain. Full-bleed
composition — image fills every edge. Wide-angle establishing composition with
extra environmental space on all sides so Ken Burns motion has room; no tight
portraits or close-up faces unless the narration names a specific detail as
the subject. No cel-shaded anime, no hard-edged digital line art, no chibi,
no Pixar 3D, no photoreal, no page matte, no polaroid border, no vignette
frame. No Lamborghinis, no stacks of cash, no gold chains, no rolex closeups,
no rocket emojis.
```

## Aspect clause (append to STYLE)

Always include the project's aspect explicitly in the STYLE block so the image
model doesn't fall back to its default. Match the clause to the project:

- **9:16** → "Composed for a vertical 9:16 frame (output 1080×1920). Every named subject sits entirely inside the 9:16 boundary with ≥15% margin on every edge. Never use landscape composition cues."
- **16:9** → "Composed for a landscape 16:9 frame (output 1920×1080). Every named subject sits entirely inside the frame with ≥15% margin on every edge. Stack subjects left-to-right."
- **1:1** → "Composed for a square 1:1 frame (output 1080×1080). Balanced negative space on all four sides."
- **4:5** → "Composed for a portrait 4:5 frame (output 1080×1350)."

## Body-language poses (Finance Bro + Dr Reid share these)

| Pose | When |
|---|---|
| PRESENTER | Default. One hand gesturing forward/up at a card or stat. |
| EXPLAINER | Sub-point intro. Both hands at waist, palms open. |
| OBSERVER | Chart reveal. Watching a data element. |
| CALM_TEACHER | Payoff / button. Arms loose, small closed-mouth smile. |
| CONCERNED | Myth-bust. Slight frown, hand raised in "wait-but-check-this". |
| WARM_NOD | Loop-close. Small nod, one hand acknowledging. |

## Chart moments (always 3 frames)

When the beat is a chart:
1. **Tease** — chart visible but data dimmed, host PRESENTER gesturing toward it.
2. **Reveal** — full contrast, gold glow on THE number, host OBSERVER watching.
3. **Interpret** — host steps in front, EXPLAINER pose, chart faded behind, ink annotation.

Never two charts back-to-back — always a host beat between.

## Failure patterns to avoid

- **Two subjects in one frame** → split into two beats, guaranteed cleaner composition.
- **Close-up of stick-figure face** → dot-eyes look creepy at close range; prefer medium-wide.
- **Text in the frame that isn't a chart** → model mangles it. Only render text inside explicitly-named stat cards.
- **Lambo / stacks of cash / gold chains / rocket** — banned across all series.
- **White studio backdrop** — character refs are studio portraits, the model tries to inherit the void. The STYLE override kills it; never omit the override.

## Hard rules (universal across all 5 series — added 2026-04-29)

These two rules are non-negotiable. They were crystallised from EP006 of Constantly Unemployed (VO_061 rendered with a literal NIKE wordmark + swoosh on a camo cloud, in a cubicle that the prompt explicitly excluded). Both defects in one frame, both load-bearing for legal exposure + composition integrity.

### 1. Brand logos are NEVER rendered visibly

reviewer's verbatim rule (2026-04-29):

> "I cannot use brand names like Nike to be depicted at all. Nike Tech Fleece can stay (just remove the Nike logo) and all brand logos should they appear."

Every prompt's STYLE block carries this defensive clause:

```
NO Nike swoosh logo, NO Nike wordmark, NO Adidas stripes, NO Apple logo, NO recognizable brand logos rendered visibly. Wardrobe text "Nike Tech Fleece" describes the garment style only — DO NOT render any logo on the fabric. Generic athletic wear textures only.
```

Wardrobe text in the prompt may name brand-style garments ("Nike Tech Fleece tracksuit", "Tom Ford double-breasted suit"). The brand-named text never appears in the rendered image — only the textile and cut do. Spot-check every wardrobe-zone, watch-zone, laptop-lid, car-badge, sneaker, beverage can in every render. Regenerate if any logo slipped through.

### 2. Abstract / metaphor cutaways run with zero refs

Mental-cutaway, webhook-icon-morph, conceptual-transition, and other abstract metaphor beats MUST run as pure text-to-image with NO refs attached — no protagonist ref, no location plate, no prop ref. Refs (location plate + protagonist ref) override the abstract directive every time and force the cutaway to render as the location with the metaphor reduced to a tiny element on a screen / wall.

**Authoring convention:** set `wardrobe: "CUTAWAY"` in the prompts JSON for any abstract metaphor beat. The episode's `gen_frames_v2.py` (or equivalent) detects this signal + `"no people in frame"` + an abstract marker (e.g. `tone — abstract`, `cloud-icon transition`, `shape-morph`, `abstract painted illustration`, `painterly cutaway`, `morphing through`/`morphing into`) and routes the call with `refs=[]`.

A `MENTAL-CUTAWAY` beat that still shows the protagonist (e.g. an internal-note lighting shift on the same protagonist composition) is NOT an abstract cutaway and DOES get refs. The detector requires `wardrobe="CUTAWAY"`/empty AND `"no people in frame"` to fire — protagonist-bearing internal-note beats fail both checks.

**Defensive cutaway STYLE clause:**

```
NO Nike swoosh, NO brand logos, NO Nike wordmark, NO Adidas stripes, NO Apple logo, NO recognizable trademarked symbols. NO cubicle, NO desk, NO monitor, NO desk lamp, NO office furniture, NO Kody, NO people, NO faces, NO characters. Pure abstract Ghibli shape-morph cutaway only.
```

Adapt the location-exclusion list per series (CEOANIMATED: NO loft / NO penthouse / NO trading floor; Constant Domination: NO bullpen / NO Tokyo hotel; Dr Reid: NO clinic / NO body cavity; Finance Bro: NO trading desk / NO ATM).

### 3. Product placement consistency — canonical ref + verbatim cover description

reviewer's verbatim rule (2026-04-29):

> "Image #15 should look like Image #16 every time it's generated, also same with any product placement."

Every recurring product (Clarity Books books, merch, any branded prop) has ONE canonical reference image stored in the series's `Locations/<product>_cover.jpg`. Every render of the product MUST do BOTH:

1. **Attach the canonical ref FIRST** in the FAL refs list (before protagonist + location plates). The book is the recognizable brand asset; protagonist and location come second. In `refs_for()`, drop the location plate before dropping the book ref if the 4-ref cap is hit on a close-up where location is incidental.
2. **Describe the cover verbatim in the prompt's STAGE block** via a `PROP — <product name>:` paragraph that names colour, layout, title text, photographic content, AND explicit negative descriptions of every wrong variant the model has produced before.

The model invents a cover when the prompt is vague. Either the ref alone or the description alone is insufficient — both are required.

**Failure mode (EP006 Constantly Unemployed v4):** the canonical Clarity Books AI Mastery Guide ref was registered against the project (`clarity_book_url` in `_gen_cache.json` returned the canonical Powell-at-money-printer cover), AND the book was attached as a ref to book-mention segments via `refs_for()`. But the prompts contained the legacy SCENE line "the canonical Clarity Books cover art (small geometric AI motif over a warm gradient, Clarity Books wordmark at the bottom)". The model rendered the prompt-described wrong cover and ignored the ref every time. the reviewer rejected v4 with the rule above.

**Fix pattern:** strip every legacy wrong-cover phrase from book-mention prompts and inject a verbatim PROP block:

```
PROP — Clarity Books "AI Mastery Guide" book held in hand: portrait orientation, solid black background top half, white all-caps title "AI MASTERY GUIDE" centered top-third, smaller caps subtitle "BUILD YOUR MONEY PRINTER: VOL I" below it, bottom half is a colour photograph of a grey-haired man in glasses and dark suit with blue tie standing left-of-frame at the controls of an industrial money printer with rolls of US dollar bills feeding through the press. NO peach gradient. NO geometric icosahedron logo. NO "on Clarity Books" tagline. The cover MATCHES the attached reference image exactly — do not invent a substitute.
```

Adapt the description per product (Wealth Building Blueprint Vol 1-4 covers carry colour-coded descriptions; future merch carries its own canonical block).

**Authoring checklist before render:**

- [ ] Canonical ref saved at `<Series>/Locations/<product>_cover.jpg` and verified visually (Read the JPG; confirm it matches the description).
- [ ] Series Bible's "Props canonicals" section names the product + filename + verbatim cover description + negatives.
- [ ] `refs_for()` attaches the canonical ref first for the relevant `BOOK_HERO_SEGS` set; book stays in the ref list at the 4-cap (location drops first).
- [ ] Every prompt that names the product in narration or STAGE has the verbatim PROP block.
- [ ] After regen, Read at least one rendered JPG per book-mention segment cluster; confirm the canonical cover (no peach, no icosahedron, no "Volume One" instead of "VOL I").

Pattern reference script: `Constantly Unemployed/Episodes/EP006_the_admins_gambit/fix_book_cover_v2.py`.

#### Subtle composition (always-on)

reviewer's second verbatim rule (2026-04-29, EP006 v5 reject):

> "Product placement is only supposed to be in specific places where it makes sense to have it within the video according to the script, not randomly placed. When it is randomly placed, it should be somewhere in passing, like maybe he opens his bag and the corner of the book shows, or if he's at home playing the game, the book is on the table. It doesn't have to be. I don't want the character to always be holding the book to do the product placement. It just needs to be subtle."

The canonical-cover lock above protects the COVER. This subsection locks the FRAMING. Both rules apply together.

Failure mode (EP006 v5): canonical PROP block injected into 17 book-mention prompts (cover lock held) but every render came back as a held-up hero close-up at center frame, occupying 25–40% of the frame. Cover description anchored cover content; did not anchor composition. Result: billboard-insert effect, 17 times in one episode.

Six operational rules for every product-placement prompt across all 5 series:

1. Script-mentioned moments only. Product appears in-frame only when narration / dialogue calls it out in this beat or the immediately adjacent beat. No filler placement.
2. Background prop, never visual anchor. Never held up to camera, never centered. Protagonist face / action / environment is the visual anchor.
3. Frame area cap: < 12% of frame. Estimate before render; rewrite if exceeded.
4. Preferred compositions: corner peeking out of an open bag (spine + top edge only); edge of cover visible on a coffee table beside a foreground object; partially under a laptop, only bottom third visible; spine sticking out of an open backpack on the floor; prop in a still-life beside the protagonist on a desk corner / nightstand / kitchen counter.
5. Protagonist anchors the composition.
6. Canonical cover lock still applies on visible portions.

Splice template (paste into STAGE):

```
PROP placement — <product name>: BACKGROUND PROP only, NEVER held up to camera, NEVER centered, NEVER the visual anchor. <Pick one: corner peeking out of [protagonist]'s open bag / edge visible on the coffee table beside [foreground object] / spine sticking out of an open backpack / partially under the laptop with only the bottom third of the cover showing / spine visible on a shelf among other books>. Product occupies less than 12% of the frame. [Protagonist]'s <face / action / environment> is the visual anchor; the product is contextual.
```

When the visible portion shows cover content, append the canonical PROP description from the previous subsection.

Authoring checklist (extends the canonical-cover checklist):

- [ ] No product in a frame whose narration / dialogue does not name the product in this beat or the immediately adjacent beat.
- [ ] No prompt directs the protagonist to hold the product up.
- [ ] No prompt centers the product.
- [ ] Every product-placement prompt includes a partial-occlusion or edge-crop directive.
- [ ] Frame area cap respected (estimated < 12%).
- [ ] After regen, Read at least one rendered JPG per product-mention cluster; confirm protagonist reads first, product reads as background decoration.

Pattern reference (vault): `Constantly Unemployed/Feedback/2026-04-29-subtle-product-placement.md`.
