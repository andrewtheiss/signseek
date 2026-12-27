# SignSeek Quantitative Evaluation

Measured with the three open-licensed ASL videos in `sample_media/`, indexed live with Sign-Speak IRIS 5 on December 27, 2026 (PT). Reproduce without API calls or credits:

```bash
python scripts/evaluate.py --output data/evaluation_results.json
```

Live API responses, client telemetry, and the usage report are saved in `data/live_iris5_evidence.json`. All 18 stored segments were checked against the completed jobs returned by Sign-Speak.

## Angle 1 — Natural-Pause Segmentation vs. Fixed 10-Second Chunking

The local motion-energy segmenter is used for uploaded videos and for optional per-segment indexing. Default live indexing of videos up to 180 seconds sends the whole video and uses IRIS 5's native timed segments.

| Video | Duration (s) | Segments | Natural-pause cuts | Pause-cut motion | Fixed-cut motion | Reduction |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| NWS lightning safety | 75.6 | 7 | 6/6 | 0.2346 | 0.4446 | 47.2% |
| FCC captioning | 69.4 | 7 | 4/6 | 0.3731 | 0.7166 | 47.9% |
| Travis ASL alphabet | 45.1 | 4 | 2/3 | 0.2047 | 0.3064 | 33.2% |
| **Overall** | **190.2** | **18** | **12/15** | **0.2840** | **0.5081** | **44.1%** |

This measures motion at cut points, not translation accuracy.

## Angle 2 — Search Retrieval on Live Transcripts

The original 15-query benchmark was written for the placeholder demo transcripts. On the live transcripts it scored 6.7% P@1 (1/15), 13.3% Hit@3 (2/15), and 0.1000 MRR@10, using its original video and segment-index labels. Those labels no longer correspond to the same content.

A new benchmark, `data/search_benchmark.json`, contains 15 queries written after reading the live IRIS 5 transcripts and before running those queries: three each for exact phrases, combined tokens, word stems, synonyms, and misspellings. Every live segment was read, and each segment expressing the query's intended topic was labeled relevant, allowing multiple relevant segments per query. Three additional queries cover topics absent from the live transcripts. The FCC video contributed no searchable text.

| Search | Queries | P@1 | Hit@3 | Recall@3 | MRR@10 |
| --- | ---: | ---: | ---: | ---: | ---: |
| SignSeek | 15 | 100.0% (15/15) | 100.0% (15/15) | 91.7% | 1.0000 |
| Literal substring baseline | 15 | 33.3% (5/15) | 33.3% (5/15) | 33.3% | 0.3333 |

P@1: the first result is relevant. Hit@3: at least one of the first three results is relevant. Recall@3: average fraction of all relevant segments found in the first three results. The baseline returns segments containing the literal query, in library order.

| Category | Queries | P@1 | Recall@3 |
| --- | ---: | ---: | ---: |
| Exact | 3 | 100.0% | 100.0% |
| Token | 3 | 100.0% | 100.0% |
| Stem | 3 | 100.0% | 91.7% |
| Synonym | 3 | 100.0% | 66.7% |
| Fuzzy | 3 | 100.0% | 100.0% |

All 3 negative queries returned no matches. Median local search time was 3.245 ms per query (one run per query).

**Limitation:** this is a small benchmark built from the same 17 nonempty transcripts it searches, with labels assigned by one reviewer. It measures retrieval over the stored text, not whether that text faithfully represents the signing.

## Angle 3 — Live IRIS 5 Latency, Cost, and Transcript Coverage

| Request | Model | Billed input (s) | Latency (s) | Cost (USD) | Nonempty transcript |
| --- | --- | ---: | ---: | ---: | --- |
| NWS lightning safety | `iris.5.gaze` | 75.642 | 53.29 | $0.3782 | Yes |
| FCC captioning | `iris.5.gaze` | 69.400 | 26.49 | $0.3470 | No |
| Travis ASL alphabet | `iris.5.gaze` | 45.145 | 39.13 | $0.2257 | Yes |
| Signed search clip | `iris.5.glance` | 10.010 | 24.89 | $0.0209 | Yes |

Latency is client-side elapsed time, including upload and polling. The three whole-video indexing requests took **118.92 s** in total (**39.64 s** mean) for 190.19 s of video and cost **$0.9509** at $0.30/min. Signed search used `iris.5.glance` at $0.125/min.

The signed-search clip is seconds 1–11 of the public-domain NWS video (`sample_media/nws_lightning_query.mp4`). IRIS 5 returned **"Can it be raining? Can it be lightning?"**, which retrieved **1** matching segment: the opening NWS segment at 1.268 s.

The FCC whole-video request returned an empty transcript. The previous client then automatically submitted FCC segments; the run was stopped after three such requests, all also empty. Those redundant requests cost $0.1320. The client no longer performs this automatic fallback.

**Total usage reported by Sign-Speak:** 226.597 input seconds across 7 requests, **4.415 credits = $1.1038** at $0.25 per credit.

| Video | Stored segments | Nonempty segments | Time covered by nonempty segments |
| --- | ---: | ---: | --- |
| NWS lightning safety | 10 | 10 | 48.6/75.6 s (64.2%) |
| FCC captioning | 1 | 0 | 0.0/69.4 s (0.0%) |
| Travis ASL alphabet | 7 | 7 | 35.3/45.1 s (78.2%) |

Coverage only measures the time spans returned by IRIS 5; gaps can include pauses. The live transcripts were kept unchanged. A visual spot check found that the NWS transcript differs substantially from the captions burned into that video: for example, IRIS 5 returned "If you feel an earthquake, get out of the house and get away from the car." where the video's on-screen text advises going inside a fully enclosed building or a hard-topped metal vehicle. The FCC video contains visible signing and captions but produced no transcript. The Travis alphabet video produced a transcript consistent with an introduction to ASL and fingerspelling. No formal translation-accuracy score or Deaf-user study was measured.
