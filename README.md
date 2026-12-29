# SignSeek — Ctrl+F for Signed Video

## Judge quickstart

Find a passage in a signed video and replay it in ASL. The four sample videos and their saved IRIS 5 results are included. No account, API key or seeding required.

1. Extract the zip into a writable folder. Install **Python 3.11+** with pip and venv. For camera clips, file uploads and cropping, put FFmpeg and FFprobe on PATH.
2. Open a terminal in the folder containing this README. Run **`.\run.bat`** on Windows or **`sh run.sh`** on macOS/Linux. First launch installs dependencies into `.venv` and normally needs internet. Later launches reuse it offline.
3. Open **[http://127.0.0.1:8000](http://127.0.0.1:8000)**. Search for **social media**, jump to the CDC passage near 2:50, and try looping it at 0.75×. Stop the server with Ctrl+C.

For an offline signed-search walkthrough, click **Try a signed example** under the search box. It plays `sample_media/deaf_culture_acquisition_query.mp4`, shows its saved IRIS 5 result (“Deaf culture, in the past, came from Deaf schools and Deaf clubs…”), and jumps to *Introduction to Deaf Culture*. Recognition of new signing requires a configured server and internet access. Edits persist in `data/library.json` and saved moments in `data/moments.json`.

**Before sharing or reprocessing any sample footage**, verify signer consent or authorization for that use. See [media credits and clearance status](sample_media/LICENSES.md).

### Sample video credits

The sample ASL videos come from Wikimedia Commons and are open-licensed or US federal government public-domain works. Full provenance, conversion notes and clearance status are in [sample_media/LICENSES.md](sample_media/LICENSES.md).

| File | Source | License | Attribution |
| --- | --- | --- | --- |
| `sample_media/travis_asl_demo.mp4` | [American Sign Language demo - Travis Dougherty](https://commons.wikimedia.org/wiki/File:American_Sign_Language_demo_-_Travis_Dougherty.ogv) | [CC BY-SA 3.0](https://creativecommons.org/licenses/by-sa/3.0/) | Travis Dougherty / Fuzheado via Wikimedia Commons |
| `sample_media/deaf_culture_intro.mp4` | [Deaf culture intro](https://commons.wikimedia.org/wiki/File:Deaf_culture_intro.webm) | [CC BY 3.0](https://creativecommons.org/licenses/by/3.0/) | Tyler Hetu via Wikimedia Commons |
| `sample_media/deaf_community.mp4` | [Deaf community 1](https://commons.wikimedia.org/wiki/File:Deaf_community_1.webm) | [CC BY 3.0](https://creativecommons.org/licenses/by/3.0/) | Tyler Hetu via Wikimedia Commons |
| `sample_media/cdc_parents_supporting_children.mp4` | [ASL Video Series: Parents Supporting Children](https://commons.wikimedia.org/wiki/File:ASL_Video_Series-_Parents_Supporting_Children.webm) | Public domain (US federal government, 17 U.S.C. § 105) | Centers for Disease Control and Prevention (CDC) |
| `sample_media/deaf_culture_acquisition_query.mp4` (signed-search example) | [Deaf culture Acquisition](https://commons.wikimedia.org/wiki/File:Deaf_culture_Acquisition.webm), first 10 seconds | [CC BY 3.0](https://creativecommons.org/licenses/by/3.0/) | Tyler Hetu via Wikimedia Commons |

The videos were converted to H.264 MP4 with FFmpeg (resized or trimmed in some cases). The Travis video and its converted copy remain under CC BY-SA 3.0.

## Core Capabilities
1. **Natural-Pause ASL Segmentation (Deterministic):** Analyzes frame-to-frame motion energy with OpenCV to detect natural signing pauses, cutting cut-point motion energy by **56.1%** vs. naive 10-second fixed chunking (`EVALUATION.md`). Used for uploaded videos and optional per-segment indexing.
2. **Sign-Speak IRIS 5 Integration (`/v1`):** Submits videos/clips to `POST https://api.sign-speak.com/v1/sign/translations` (`iris.5.gaze` for library indexing, `iris.5.glance` for signed queries) with content-hash caching, `Idempotency-Key`, fail-fast `402`/`quota_exceeded` handling, and cleanup of separately uploaded remote files. By default, new videos up to 180 seconds are indexed whole using IRIS 5's native timed segments. An optional signer-region crop sends only part of the frame for recognition.
3. **Dual-Mode Search (Type-to-Search + Sign-to-Search):** Token-boundary exact phrase matching, Snowball stemming, curated synonyms, IDF weighting for full-sentence questions, and bounded fuzzy matching with HTML-safe highlighting. When nothing clears the score floor, the closest moments are shown and labeled as such.
4. **Visual-First UX:** Zero audio reliance, high-contrast layout, motion-energy timeline scrubber with clickable match pins, a fixed **1.5-second pre-roll** for search matches (playback starts 1.5 seconds before the match, or at 0) & **Loop Clip** replay, webcam lighting and contrast checks, in-page transcript correction with revert to the AI text (`human_corrected`), saved moments and links that open at a timestamp, keyboard navigation, playback speed selector (`0.5x`–`1.5x`), and exports (`.md`, `.json`, `.vtt`, `.srt`).

## Demo Library

| Video | Duration | Transcript segments |
| --- | ---: | ---: |
| American Sign Language Manual Alphabet Demo | 45.1 s | 7 |
| Introduction to Deaf Culture | 69.5 s | 6 |
| The Deaf Community | 47.9 s | 7 |
| CDC Parents Supporting Children | 262.9 s | 26 |

These four videos were selected from seven ASL videos tested with live IRIS 5. `EVALUATION.md` records every tested video, including those excluded because recognition was poor or empty.

## Quantitative Summary (`EVALUATION.md`)

| Angle | Metric | Measured Result |
| --- | --- | --- |
| **1. Natural-Pause Segmentation** | Cut-point motion energy vs. 10s fixed chunks (4 real ASL videos) | **-56.1%** (`0.3048` vs. `0.6937`; 28/36 natural pauses) |
| **2. Search Retrieval** | 20-query benchmark on the current live transcripts | **95.0% P@1** (19/20), **100.0% Hit@3**, **97.5% Recall@3**, **0.9750 MRR@10**; literal substring baseline 30.0% P@1 |
| **3. Live IRIS 5 Latency and Cost** | 4 current library videos (425.5 s), `iris.5.gaze` | **206.20 s** total (39.13–77.87 s per video), **$2.1273** |
| **3. Live Signed Search** | 10 s clip from a separate video, `iris.5.glance` | **24.21 s**, **$0.0209**, 8 matching segments with the current search; first is the introduction to Deaf culture |
| **3. Real-Time Signed Search** | Stop to final text at 15 fps in the app dialog (3 clips, headless Chrome) | **1.1–1.4 s** |
| **4. Transcript Fidelity** | Comparison with reference captions or official transcripts | Content-word F1 **39.4%–86.3%**; word error rate **26.2%–103.3%** across the four library videos |

The bundled library contains 46 unchanged live IRIS 5 transcript segments. Recognition captures the main topics of these videos but is not word-for-word: some passages are condensed, paraphrased, or incorrect. Search scores measure retrieval over the stored transcripts, not translation accuracy. Across all tests, including excluded videos and the December 29 signed-search timing runs, Sign-Speak reported **19.908 credits ($4.9770)**.

## Live Sign-Speak IRIS 5

Set the API key before starting the server.

```powershell
# Windows PowerShell
$env:SIGN_SPEAK_API_KEY = "<your key>"
```

```bash
# macOS and Linux
export SIGN_SPEAK_API_KEY="<your key>"
```

Restart with the same launcher. This enables live signed search: open **Sign to Search**, turn on the camera, and sign a short question (up to 12 seconds), or choose a short clip. Use only authorized footage. A new signed query can be an MP4, MOV or WebM clip up to 20 seconds and 100 MB.

### Signed search: live, saved, or refused

Every signed-search result says where it came from.

| Label | Meaning |
| --- | --- |
| **Live IRIS 5** | IRIS 5 recognized the clip just now (a new job; it uses credit). |
| **Live IRIS 5 · real time** | Recognized just now over a live WebRTC session (see below). |
| **Saved IRIS 5 result** | The same clip was recognized earlier and that result is replayed. No new recognition runs. The note under the label says whether anything was sent (see below). |

- **Try a signed example** (under the search box) plays `sample_media/deaf_culture_acquisition_query.mp4` and shows its saved result from `data/signed_examples.json`. It works without an API key and never uses credit, even when a key is set.
- Without an API key, a clip with no saved result is refused with a clear message (HTTP 503). SignSeek never substitutes a made-up query.
- Uploading a clip that is already in `data/iris_cache.json` replays the saved result and sends nothing. For a new live recognition, use a clip that has not been recognized before, or the real-time path, which does not use the cache.
- If the local cache is empty but Sign-Speak still has the job for the same clip, it returns that job (`Idempotent-Replayed: true`). SignSeek labels that **Saved** too, and the note says the clip was sent (`saved_source` is `sign_speak` in the API response, `local` otherwise).
- If a real-time attempt fails and the regular request then returns a saved result, the note says that some of the clip may already have been sent.
- `data/signed_examples.json` is generated from the real cached job by `python scripts/build_signed_examples.py`.

### Real-time signed search (optional, off by default)

Set `SIGNSEEK_REALTIME=1` (with `SIGN_SPEAK_API_KEY`) to recognize signing over Sign-Speak's real-time WebRTC API instead of uploading a recording. The server mints a one-session client secret with a fixed configuration; the browser streams the camera at about 640x480 directly to Sign-Speak, shows text while you sign, and shows the measured time from stopping to the final text. If the live session cannot start or the result does not arrive, the recording made alongside it is sent the regular way.

The session is opened when the camera is turned on, so the first take starts quickly, but the camera picture is only sent while a take is being recorded. Until **Start signing** finishes its countdown, and again from **Stop and search** or **Cancel**, the call carries a plain grey placeholder instead of the camera picture.

Recognition runs at 15 fps by default because it was faster from stop to final text than 30 fps in live tests.

**Recognize clip live** in the same dialog plays a chosen video clip into a live session, so someone who does not sign can demonstrate live recognition with a real signer's clip. The result is labeled as a chosen clip.

| Setting | Default | Notes |
| --- | --- | --- |
| `SIGNSEEK_REALTIME` | off | `1` turns the feature on. `/api/status` reports `realtime_enabled` and `realtime_available`. |
| `SIGNSEEK_REALTIME_MODEL` | `iris.5.glance` | Final text model. Must be an IRIS 5 model. |
| `SIGNSEEK_REALTIME_INTERIM_MODEL` | `iris.5.glimpse` | Model for text shown while signing; `none` uses the final model. A session with two models is billed at the more expensive one. |
| `SIGNSEEK_REALTIME_FPS` | `15` | Frame rate recognition runs at: `15` or `30`. |
| `SIGNSEEK_REALTIME_MINTS_PER_MINUTE` / `_PER_HOUR` | `6` / `40` | Limits on new sessions. |
| `SIGN_SPEAK_QUERY_POLL_INTERVAL_SEC` | `0.5` | How often a regular signed-search job is checked. |
| `SIGNSEEK_QUERY_DOWNSCALE` | on | Uploaded query clips larger than 960 px on the long side are shrunk to 480 px high before a live request. |

The secret key stays on the server, the client secret is never logged, and the browser cannot change the session settings. The client secret is only ever sent to the Sign-Speak API it was issued for, and error text from Sign-Speak is masked for credentials before it is shown or written to telemetry.

Turn this on only where you trust everyone who can reach the server, such as your own computer. Anyone who can load the page can start live sessions billed to your key. The server limits how many sessions start, but it cannot limit how long one lasts. Before using it on a public host, give the key its own credit budget with the Sign-Speak admin API.

For the Python commands below use `.venv/bin/python` on macOS/Linux or `.venv\Scripts\python.exe` on Windows. To index one video, run `python scripts/index_live_iris5.py --video <video-id>`. Omitting `--video` indexes the entire library. The cache matches the same bytes, model and exact hint. Changing the hint or crop may incur charges. The long CDC video retains whole-video indexing in auto mode.

Reindexing preserves human corrections and their original times. If a new machine caption overlaps a correction, SignSeek omits that caption in full because it cannot reliably split its text. The CLI and the `X-SignSeek-Omitted-Captions` response header report the count. Per-segment indexing skips reviewed clips. Corrections spanning the entire video skip recognition. If another index finishes first, the stale request returns HTTP 409 and leaves the saved index intact.

`python scripts/seed_samples.py` recreates the library with empty, unindexed segments. It refuses to overwrite live or corrected transcripts unless you pass `--force`.

### Optional Signer-Region Cropping

If a video places the signer beside slides, graphics, or captions, you can send only the signer region to IRIS 5. The region is `x,y,width,height`, expressed as fractions of the frame from 0 to 1. Include the face and both hands throughout the video. The same fixed region is used for the entire video, and playback and timestamps continue to refer to the original video.

Preview a crop locally without making an API call:

```bash
python -m signseek.preprocess input.mp4 preview.mp4 --crop 0,0,0.6,1
```

Then index with that region:

```bash
python scripts/index_live_iris5.py --video <video-id> --crop 0,0,0.6,1
```

In the web app, open **Advanced & Export Tools** below the video, then **Signer region for indexing (optional)**, enter the region, and click **Index with IRIS 5**. The API accepts the same value:

```text
POST /api/videos/<video-id>/index?crop=0,0,0.6,1
```

The region is saved with the video and reused for later indexing. Clear the field in the web app, or pass `--crop none` (`crop=none` in the API), to return to the full frame. Cropping is off by default. In the NWS lightning-safety test, cropping did not substantially improve recognition; see `EVALUATION.md`.

By default, SignSeek sends the video title to IRIS 5 as the `hint` parameter, which Sign-Speak documents as context such as names or topic. Pass `hint` to the indexing API to provide different context.

## Running Tests

```bash
pytest -v
```

The frontend rendering test uses Node.js 22+ and Chrome or Chromium and is skipped if they are unavailable. The signed-search and real-time tests in `tests/js` use Node.js 18.15+ with mocks only (no browser, camera, network, or credit).

## Media Licenses

See `sample_media/LICENSES.md`.

## Build a local release

From a reviewed checkout, run `python scripts/package_release.py`. The script reads the **Git index**. Include new files in the index before building. It excludes the submission draft, demo script, filming plan, unstaged changes and untracked files. It rejects private paths and scans the archived bytes for common key and token patterns. Review the contents manually too. The local output is `dist/SignSeek.zip`. Nothing is uploaded. Test the extracted copy in a clean folder and resolve the [authorization checklist](sample_media/LICENSES.md) before distribution.
