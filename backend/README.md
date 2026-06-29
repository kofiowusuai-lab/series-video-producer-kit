# Backend Restore Slot

This directory is reserved for the contact-sheet backend app.

The source copy available on this machine was offloaded/corrupted: every copied backend source file was non-empty but contained only null bytes. That copy was removed so this repo does not ship unusable code.

## Expected Backend Responsibilities

The producer/orchestrator expects a Next.js backend with API routes for:

- series and episode provisioning
- project metadata
- script upload
- TTS
- transcription
- alignment and resegmentation
- prompt storage
- frame generation job submission and polling
- frame patching
- white-border QA
- final video rendering
- optional YouTube upload

See `../producer-skill/reference/api.md` for the endpoint contract.

## Restore Options

1. Clone the original backend Git remote into this directory.
2. Copy the backend from another machine where the source is not offloaded.
3. Rebuild a compatible backend using the API contract in `../producer-skill/reference/api.md`.

After restoring, add backend-specific `.env.example` values, run its test/build command, and update `docs/setup/backend.md` with any project-specific steps.
