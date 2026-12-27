# SignSeek — Ctrl+F for Signed Video

SignSeek makes American Sign Language (ASL) lectures, study notes, and community videos searchable by timestamp—whether you type a query or sign one on camera. It translates ASL into English text and jumps to the matching moment in the original signed video.

## Core Capabilities
1. **Natural-Pause ASL Segmentation (Deterministic):** Analyzes frame-to-frame motion energy with OpenCV to detect natural signing pauses, cutting cut-point motion energy by **44.1%** vs. naive 10-second fixed chunking (`EVALUATION.md`). Used for uploaded videos and optional per-segment indexing.
2. **Sign-Speak IRIS 5 Integration (`/v1`):** Submits videos/clips to `POST https://api.sign-speak.com/v1/sign/translations` (`iris.5.gaze` for library indexing, `iris.5.glance` for signed queries) with content-hash caching, `Idempotency-Key`, fail-fast `402`/`quota_exceeded` handling, and cleanup of separately uploaded remote files. By default, videos up to 180 seconds are indexed whole using IRIS 5's native timed segments.
3. **Dual-Mode Search (Type-to-Search + Sign-to-Search):** Token-boundary exact phrase matching, Snowball stemming, curated synonyms, and bounded fuzzy matching with HTML-safe highlighting and a strict score floor.
4. **Visual-First UX:** Zero audio reliance, high-contrast layout, motion-energy timeline scrubber with clickable match pins, a fixed **1.5-second pre-roll** for search matches (playback starts 1.5 seconds before the match, or at 0) & **Loop Clip** replay, webcam lighting/clarity/framing readiness checks, inline transcript correction (`human_corrected`), playback speed selector (`0.5x`–`1.5x`), and exports (`.md`, `.json`, `.vtt`, `.srt`).

## Quantitative Summary (`EVALUATION.md`)

| Angle | Metric | Measured Result |
| --- | --- | --- |
| **1. Natural-Pause Segmentation** | Cut-point motion energy vs. 10s fixed chunks (3 real ASL videos) | **-44.1%** (`0.2840` vs. `0.5081`; 12/15 natural pauses) |
| **2. Search Retrieval** | 15-query benchmark built from the live transcripts | **100% P@1** (15/15), **91.7% Recall@3**, **1.0000 MRR@10**; literal substring baseline 33.3% P@1 |
| **3. Live IRIS 5 Latency and Cost** | 3 whole videos (190.2 s), `iris.5.gaze` | **118.92 s** total (26.49–53.29 s per video), **$0.9509** |
| **3. Live Signed Search** | 10 s public-domain clip, `iris.5.glance` | **24.89 s**, **$0.0209**, 1 matching segment |

The bundled library contains live IRIS 5 output. Two of the three videos returned transcripts (17 nonempty segments); the FCC video returned an empty transcript. The NWS lightning-safety transcript also differs substantially from the captions embedded in that video. Search scores measure retrieval over the stored transcripts, not translation accuracy. Including three redundant requests made before that fallback was removed and the signed-search test, the live run used **4.415 credits ($1.1038)**.

## Quickstart

Requires Python 3.11+ and FFmpeg (including `ffprobe`) for uploading and segmenting videos. The repository includes the indexed library, sample videos, and evaluation data, so no API key or seeding step is needed to browse and type searches.

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

# Run locally on loopback
uvicorn signseek.app:app --host 127.0.0.1 --port 8000
```

Open `http://127.0.0.1:8000` in your browser. Try searching for `American Sign Language` or `cell phone`.

### Live Sign-Speak IRIS 5

```bash
export SIGN_SPEAK_API_KEY="your-secret-key"
uvicorn signseek.app:app --host 127.0.0.1 --port 8000
```

This enables live signed search. To try it, upload `sample_media/nws_lightning_query.mp4` through **Sign to Search**.

To index the library again, run `python scripts/index_live_iris5.py`. The bundled cache reuses completed results for the same video and model. New requests consume Sign-Speak credits.

`python scripts/seed_samples.py` recreates the original library with placeholder demo transcripts. It refuses to overwrite live or corrected transcripts unless you pass `--force`.

## Running Tests

```bash
pytest -v
```

The frontend rendering test uses Node.js 22+ and Chrome or Chromium and is skipped if they are unavailable.

## Media Licenses

See `sample_media/LICENSES.md`.
