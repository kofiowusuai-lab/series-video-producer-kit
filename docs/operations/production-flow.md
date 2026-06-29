# Production Flow

1. Pick the episode from `state.md`.
2. Write or approve the script.
3. Provision the backend project.
4. Upload script and set voice.
5. Generate TTS.
6. Transcribe and align.
7. Rewrite timeline segments so each visual beat maps to a coherent narration unit.
8. Generate prompts from the series prompt framework.
9. Wire character and location references per segment.
10. Generate frames.
11. Run mechanical and visual QA.
12. Regenerate failing frames only.
13. Render the final video.
14. Produce metadata and platform copy.
15. Send for approval or create drafts.

## Operating Rules

- Do not batch a new series heavily until one or two episodes prove the format.
- Cap frame retries and report hard failures.
- Keep each series in its own folder with separate state, references, voices, and improvement logs.
- Preserve good frames and fix only defects when possible.
- Never publish automatically unless the user explicitly approves publishing.
