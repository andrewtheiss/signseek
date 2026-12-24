# SignSeek — Ctrl+F for Signed Video

SignSeek makes American Sign Language (ASL) lectures, study notes, and community videos instantly searchable by timestamp—whether you type a query or sign one on camera.

## Why SignSeek
Signed video is currently opaque: to find one moment in a 30-minute ASL lecture or safety briefing, a Deaf student or community member has to scrub blindly through the timeline. SignSeek keeps ASL as the primary medium:

1. **Natural-Pause Segmentation (Deterministic):** Analyzes frame-to-frame motion energy with OpenCV to detect natural signing pauses and partition videos into clean, non-overlapping clips sized for Sign-Speak IRIS 5.
2. **Sign-Speak IRIS 5 Integration (`/v1`):** Submits segmented clips to `POST https://api.sign-speak.com/v1/sign/translations` (using `iris.5.gaze` for library indexing and `iris.5.glance` for low-latency signed queries), handles `202 Accepted` background job polling, retries, and logs non-sensitive telemetry (`job_id`, `input_seconds`, latency) to `data/api_telemetry.jsonl`.
3. **Dual-Mode Search (Type-to-Search + Sign-to-Search):** Combines exact phrase, token, stem, domain synonym, and fuzzy matching to drop clickable match pins onto a visual timeline scrubber and jump directly to the signed moment. Signed queries show the recognized query in an editable confirmation bar so the signer stays in control.
4. **Visual-First Accessible UX:** Zero reliance on audio, high-contrast layout, keyboard shortcuts (`Ctrl+F`/`/`, `Enter`/`Shift+Enter`, `Space`, `[`/`]`), playback speed controls (`0.5x`–`1.5x`), real-time webcam lighting/framing readiness checks, and one-click exports (`.md`, `.json`, `.vtt`, `.srt`).

## Quickstart

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

# Segment the bundled open-licensed ASL sample clips into data/library.json
python scripts/seed_samples.py

# Optional: enable live Sign-Speak IRIS 5 indexing & signed search
export SIGN_SPEAK_API_KEY="s8k_sk_..."

# Run the web app
uvicorn signseek.app:app --host 0.0.0.0 --port 8000
```

Open `http://localhost:8000` in your browser.

## Demo Mode vs. Live IRIS 5 Mode
- Without `SIGN_SPEAK_API_KEY`, SignSeek runs in an explicitly labeled **Demo Sample** mode using real natural-pause segmentation on three verified open-licensed ASL videos (see `sample_media/LICENSES.md`).
- With `SIGN_SPEAK_API_KEY` set, clicking **Index with IRIS 5** or using **Sign to Search** runs live IRIS 5 recognition via `https://api.sign-speak.com/v1/sign/translations` and records verifiable job telemetry in `data/api_telemetry.jsonl`.

## Running Tests

```bash
pytest -v
```
