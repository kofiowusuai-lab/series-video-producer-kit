# Harness — turning the skill into an autonomous system

Goal: an agent picks up the next episode from a queue, runs the full pipeline,
uploads the video, logs lessons, and idles until the next tick.

## Architecture

```
cron, launchd, systemd, or a queue worker
  └── harness/run-next.sh
        └── spawns a Claude Code agent OR an Agent SDK session
              │  (loaded with this skill)
              └── runs `python producer-skill/scripts/run.py ...`
                    ├── Stages 1-11 (API + LLM stages interleaved)
                    ├── Stops after QA green OR fails after 3 retries
                    └── Returns structured JSON
```

Three ways to deploy:

### Option A — Claude Code CLI + cron (lowest effort)

One shell script + one crontab line.

`harness/series-next-up.sh`:

```bash
#!/usr/bin/env bash
# Pick the next pending episode across all configured series and produce it.
# Called by launchd/cron on the desired cadence.
set -euo pipefail

PIPELINE="${SERIES_ROOT:-$HOME/series-pipeline}"

# Pick the oldest "next_up" line from any series state.md.
next=$(grep -l '^### next_up' "$PIPELINE"/*/state.md 2>/dev/null | head -1)
[ -z "$next" ] && { echo "no episodes queued"; exit 0; }

series_dir=$(dirname "$next")
series_slug=$(basename "$series_dir" | tr '[:upper:]' '[:lower:]' | tr ' ' '_')

# Hand the task to Claude Code with the skill pre-loaded.
claude --no-interactive \
       --allow-tool 'bash,read,write,edit' \
       --prompt "Use the series-video-producer skill. Read $next, pick the topmost 'next_up' entry, call scripts/run.py with its spec, follow the skill's playbook end-to-end, then strike the entry from state.md and append the published URL to the 'shipped' section."
```

Example crontab:

```
# Every day at 05:00 local — produce one episode.
0 5 * * * /bin/bash -l -c '$HOME/series-pipeline/harness/series-next-up.sh >> $HOME/series-pipeline/logs/series-harness.log 2>&1'
```

**When to use**: quickest path; you already trust Claude Code + have auth set
up. No extra process to babysit.

### Option B — Agent SDK loop (portable, programmable)

A standalone Python process using `anthropic.ClaudeAgentSession` (see the
`claude-api` skill for canonical patterns). Agent loads this skill's SKILL.md
into its system prompt and runs `scripts/run.py` via a tool use loop.

`harness/series-harness.py` (outline):

```python
from anthropic import Anthropic
client = Anthropic()

SKILL_MD = open(os.path.expanduser(
    "$HOME/series-video-producer-kit/producer-skill/SKILL.md")).read()

def pick_next_episode() -> dict | None:
    # Scan each series state.md for a "next_up" entry. Return
    # {"series": "financebro", "kind": "short", "episode_num": 3, ...}
    ...

def run_one():
    spec = pick_next_episode()
    if not spec: return None
    resp = client.messages.create(
        model="claude-opus-4-7",
        max_tokens=8000,
        system=[
            {"type": "text", "text": SKILL_MD, "cache_control": {"type": "ephemeral"}},
        ],
        messages=[{"role": "user", "content": f"Produce this episode: {json.dumps(spec)}"}],
        tools=[{"type": "computer_20250124"}, ...],
    )
    ...

if __name__ == "__main__":
    while True:
        run_one() or time.sleep(3600)  # idle 1h if nothing queued
```

Systemd / launchd unit runs it as a daemon. Prompt-cache `SKILL_MD` via
`cache_control: ephemeral` so repeated runs don't re-tokenise the skill each
turn.

**When to use**: you want the harness to run outside Claude Code (shared
server, CI, etc.) or to instrument with custom telemetry.

### Option C — Existing task monitor integration

If Curtis already has a task monitor that posts progress updates, wire the
harness into it:

1. Agent on intake posts a task: "EP00X / <series>" with stage=Research
2. Skill transitions stage via the existing monitor CLI after each stage
3. Final Deploy stage posts the YouTube URL back to Telegram

This piggybacks on existing infra without building new notification code.

## Queue format (in series state.md)

Append a `### next_up` section to each series state.md. One episode per line,
simple YAML-ish:

```md
### next_up
- kind: short
  episode_num: 3
  title: "The Fed's 2am rate hike nobody saw coming"
  voice_id: WNPU2f2Gr5PpDLI9wPbq
  research: Episodes/Shorts/SHORT003_fed_rate_hike/research.md
  notes: "Hook on Fed surprise; chart moment is the 25bps vs expected 0."
- kind: long
  episode_num: 4
  title: "ETFs explained in 8 minutes"
  ...
```

The harness picks the first entry, runs it, and on success strikes the entry +
appends to a `### shipped` section with the published URL + runtime + cost.

## Cost + rate guardrails

Bake these into the harness loop:

- **Max episodes per day**: 2 per series (prevents runaway on a broken
  prompt-loop)
- **Max $ per episode**: shorts $1 / long-form $5 — count `generate()` calls
  via a tally in `state/<project_id>/cost.jsonl`; abort + ask user if
  exceeded
- **Fail streak**: after 2 consecutive episodes fail QA 3x, pause the harness
  and notify via Telegram

## Bootstrapping

```bash
# 1. Dry-run one episode manually before enabling cron.
cd ~/.claude/skills/series-video-producer
python scripts/run.py --series financebro --kind short --episode-num 3 \
    --title "Test" --stop-after prompts

# 2. Check state.
cat state/financebro_short003_test/state.json

# 3. Continue end-to-end once satisfied.
python scripts/run.py --project financebro_short003_test --from-stage frames

# 4. Enable the harness.
# Option A: crontab -e
# Option B: launchctl load ~/Library/LaunchAgents/series-harness.plist
```

## Improvements to the harness over time

The `state/_global/improvement.jsonl` file is the harness's memory. After
every N episodes, have the agent run a "learnings" pass:

```bash
python scripts/improve.py --since 2026-04-01 --series financebro
```

which reads the log, groups by failure mode, and appends new rules to
`reference/qa-rules.md` + the relevant series-specific prompt-patterns entry.
This closes the continuous-improvement loop.
