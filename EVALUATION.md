# SignSeek Quantitative Evaluation

All metrics below are directly measured from `scripts/evaluate.py` against the three verified open-licensed ASL videos in `sample_media/` (see `sample_media/LICENSES.md`).

## Angle 1 — Natural-Pause Segmentation vs. Fixed-Window (10s) Chunking
Cutting an ASL video at arbitrary fixed intervals frequently slices mid-sign, hurting recognition accuracy and creating jarring playback jumps. SignSeek's deterministic motion-energy segmenter (`signseek/segmenter.py`) locates low-motion rest valleys within `[5.0s, 16.0s]` and reduces cut-point motion energy by **44.1% overall** compared to naive 10-second fixed chunking:

| Video | Duration | Segments | Natural Pause Cuts | Mean Seg. Len | Pause-Cut Motion Energy | Fixed 10s-Cut Motion Energy | Cut Motion Reduction |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `nws-lightning-safety` | 75.6s | 7 | 6 / 6 | 10.81s | 0.2346 | 0.4446 | **-47.2%** |
| `fcc-dtv-captioning` | 69.4s | 7 | 4 / 6 | 9.91s | 0.3731 | 0.7166 | **-47.9%** |
| `travis-asl-alphabet` | 45.1s | 4 | 2 / 3 | 11.29s | 0.2047 | 0.3064 | **-33.2%** |
| **Overall (15 internal cuts)** | **190.1s** | **18** | **12 / 15 (80%)** | **10.56s** | **0.2840** | **0.5081** | **-44.1%** |

*Reproduce:* `python scripts/evaluate.py`

## Angle 2 — Dual-Mode Retrieval & Timestamp Localization Accuracy
Evaluated across 15 queries spanning exact phrases, multi-token queries, stemmed forms, ASL domain synonyms, and misspelled/fuzzy queries (`scripts/evaluate.py`):

| Evaluation Mode | Queries | Precision@1 | Recall@3 | MRR | Exact / Token / Stem / Fuzzy P@1 | Synonym P@1 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| **Demo-Sample Baseline** *(current)* | 15 | **93.3%** (14/15) | **100.0%** (15/15) | **0.9667** | 100% / 100% / 100% / 100% | 75.0% |
| **Live IRIS 5 (`iris.5.gaze` + `iris.5.glance`)** | Pending | *Pending credit activation* | *Pending* | *Pending* | *Pending* | *Pending* |

> **Honest Status Note:** `GET https://api.sign-speak.com/v1/usage` and `GET /v1/models` verified **HTTP 200 OK** with a 36,000-second rolling 30-day quota, but `POST /v1/sign/translations` currently returns **HTTP 402 (`insufficient_credits`: 0.000 available)** pending activation of the $100 hackathon credit on `client.sign-speak.com`. Re-running `python scripts/index_live_iris5.py && python scripts/evaluate.py` automatically populates the Live IRIS 5 row and `data/api_telemetry.jsonl` once credits are active.

## Angle 3 — IRIS 5 Latency, Real-Time Factor & 45-Minute Lecture Extrapolation
Until live credits are activated on the account, reference throughput is grounded in Sign-Speak's official published IRIS 5 REST benchmarks (`https://docs.sign-speak.com`), with live measured telemetry automatically appended by `scripts/evaluate.py` once `data/api_telemetry.jsonl` contains completed jobs:

| Model | Role in SignSeek | Published REST 2-min Latency | Published REST 10-min Latency | Implied Real-Time Factor (10-min) | Extrapolated 45-min Lecture (Serial) | Extrapolated 45-min Lecture (3 Concurrent Workers) |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| `iris.5.gaze` | Library segment indexing | 67.1s | 157.2s | 0.262x | ~11.8 min | **~3.9 min** |
| `iris.5.glance` | Short signed query search | 47.3s | 109.2s | 0.182x | ~8.2 min | **~2.7 min** |

*Live measured telemetry status:* 0 completed jobs yet (blocked on HTTP 402 `insufficient_credits` on `POST /v1/sign/translations`).
