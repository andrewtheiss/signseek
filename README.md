# SignSeek — Ctrl+F for Signed Video

SignSeek makes American Sign Language (ASL) lectures, study notes, and community videos instantly searchable by timestamp—whether you type a query or sign one on camera.

## Core Capabilities
1. **Natural-Pause ASL Segmentation (Deterministic):** Analyzes VFR-safe frame-to-frame motion energy with OpenCV to detect natural signing pauses, cutting cut-point motion energy by **44.1%** vs. naive 10-second fixed chunking (`EVALUATION.md`).
2. **Sign-Speak IRIS 5 Integration (`/v1`):** Submits videos/clips to `POST https://api.sign-speak.com/v1/sign/translations` (`iris.5.gaze` for library indexing, `iris.5.glance` for signed queries) with content-hash caching, deterministic `Idempotency-Key`, fail-fast `402`/`quota_exceeded` handling, automatic `DELETE /v1/files/{id}` cleanup, and verifiable telemetry in `data/api_telemetry.jsonl`.
3. **Dual-Mode Search (Type-to-Search + Sign-to-Search):** Token-boundary exact phrase matching, Snowball stemming, curated non-contradictory synonyms, and bounded fuzzy matching with HTML-safe `<mark>` highlighting and a strict score floor.
4. **Deaf-First Visual-First UX:** Zero audio reliance, high-contrast layout, motion-energy timeline scrubber with clickable match pins, pause-snapped pre-roll & **Loop Clip** replay, webcam lighting/clarity/framing readiness checks, inline signer transcript correction (`human_corrected`), playback speed selector (`0.5x`–`1.5x`), and one-click exports (`.md`, `.json`, `.vtt`, `.srt`).

## Quantitative Summary (`EVALUATION.md`)

| Angle | Metric | Measured Result |
| --- | --- | --- |
| **1. Natural-Pause Segmentation** | Cut-point motion energy vs. 10s fixed chunks (3 real ASL videos) | **-44.1%** (`0.2840` vs. `0.5081`; 12/15 natural pauses) |
| **2. Search Localization** | 15-query benchmark (Demo-Sample baseline) | **93.3% P@1**, **100% R@3**, **0.9667 MRR** |
| **3. IRIS 5 Throughput** | 45-min lecture extrapolation (official `iris.5.gaze` benchmark, 3 workers) | **~3.9 min** (live telemetry pending account credit activation) |

## Quickstart

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

# Segment the bundled open-licensed ASL sample clips into data/library.json
python scripts/seed_samples.py

# Optional: enable live Sign-Speak IRIS 5 indexing & signed search
export SIGN_SPEAK_API_KEY="s8k_sk_..."
python scripts/index_live_iris5.py

# Run locally on loopback
uvicorn signseek.app:app --host 127.0.0.1 --port 8000
```

Open `http://127.0.0.1:8000` in your browser.

## Running Tests

```bash
pytest -v
```
