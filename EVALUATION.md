# SignSeek Quantitative Evaluation

Evaluated on December 27, 2026 (PT). The current demo library contains four open-licensed ASL videos indexed live with Sign-Speak IRIS 5. This report also includes every earlier and excluded video that was submitted to IRIS 5. Reproduce the measurements without API calls or credits:

```bash
python scripts/evaluate.py --output data/evaluation_results.json
```

Live API responses, client telemetry, and usage reports are saved in `data/live_iris5_evidence.json`. The initial run and previous benchmark are preserved in `data/history/`.

## Videos tried and selection decisions

Seven distinct ASL videos were submitted for indexing, with two variants of the NWS video. Every indexing request used `iris.5.gaze` and sent the video title as the `hint`. No reference transcript was sent to IRIS 5.

| Video | Input | IRIS 5 result | Decision |
| --- | --- | --- | --- |
| [Travis ASL alphabet](https://commons.wikimedia.org/wiki/File:American_Sign_Language_demo_-_Travis_Dougherty.ogv) | Full frame, 960x540 | Closely follows the introduction and alphabet; omits the letter V. | Included |
| [NWS lightning safety](https://commons.wikimedia.org/wiki/File:Lightning_Safety_for_the_Deaf_and_Hard_of_Hearing_Community.webm) | Full frame, 1920x1080; signer on the left, graphics and captions on the right | Mostly incorrect, including "If you feel an earthquake, get out of the house and get away from the car." | Excluded |
| NWS lightning safety | Cropped to signer | Still mostly incorrect; see the crop experiment below. | Excluded |
| [FCC captioning](https://commons.wikimedia.org/wiki/File:Closed_Captioning_and_the_DTV_Transition_in_ASL.ogv) | Full frame, 384x288; small signer with captions over the body | Empty transcript. Three additional segment requests were also empty. | Excluded |
| [Deaf culture intro](https://commons.wikimedia.org/wiki/File:Deaf_culture_intro.webm) | Full frame, 1280x720 | Captures the main points in a condensed paraphrase; omits the discussion of capital-D Deaf and lowercase deaf. | Included |
| [The Deaf Community](https://commons.wikimedia.org/wiki/File:Deaf_community_1.webm) | Full frame, 1280x720 | Captures most topics, including Anna Mindess and the UN convention. One segment, "It's not related to Deaf culture.", is incorrect. | Included, with this error retained for the correction demo |
| [The Tortoise and the Hare](https://commons.wikimedia.org/wiki/File:ASL_Literature_-The_Tortoise_and_the_Hare.webm) | Full frame, 1280x720 | Captures the race but introduces a squirrel and "Mr. Wonka". No reference transcript was found. | Excluded because the transcript appeared unreliable |
| [CDC Parents Supporting Children](https://commons.wikimedia.org/wiki/File:ASL_Video_Series-_Parents_Supporting_Children.webm) | Full frame, 1280x720; entire 262.9 s video | Follows the main topics of the official transcript, with paraphrases and some differences in detail. | Included |

The library was selected after reviewing these live results, so its quality is not representative of arbitrary ASL videos. All stored library transcripts are unchanged IRIS 5 output.

Other videos were previewed but not submitted to IRIS 5: CDC COVID-19 prevention tips (the signer becomes a small inset), the White House West Wing tour (changing scenes and some burned-in captions), USDA microwave safety (burned-in captions), CDC slow-the-spread guidance (clear framing, but its linked transcript could not be retrieved), and CDC extreme-heat guidance (spoken video, not ASL). Two separate clips were used only for signed search, as described in Angle 3.

## Angle 1 — Natural-Pause Segmentation vs. Fixed 10-Second Chunking

The local motion-energy segmenter is used for uploaded videos and for optional per-segment indexing. Default live indexing of new videos up to 180 seconds sends the whole video and uses IRIS 5's native timed segments. The CDC video is longer than 180 seconds and was explicitly indexed as a whole video.

| Video | Duration (s) | Segments | Natural-pause cuts | Pause-cut motion | Fixed-cut motion | Reduction |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Travis ASL alphabet | 45.1 | 4 | 2/3 | 0.2047 | 0.3064 | 33.2% |
| Deaf culture intro | 69.5 | 7 | 6/6 | 0.3688 | 0.8647 | 57.3% |
| The Deaf Community | 47.9 | 5 | 3/4 | 0.3245 | 0.7434 | 56.4% |
| CDC Parents Supporting Children | 262.9 | 24 | 17/23 | 0.2977 | 0.7066 | 57.9% |
| **Overall** | **425.4** | **40** | **28/36** | **0.3048** | **0.6937** | **56.1%** |

The overall values average all cut points, so the longer CDC video contributes more cuts. This measures motion at cut points, not translation accuracy or whether a cut falls on a linguistic boundary.

## Angle 2 — Search Retrieval on Live Transcripts

The frozen benchmark in `data/search_benchmark.json` contains 20 queries written on December 27, 2026 for the rebuilt library before running those queries. It includes exact phrases, combined tokens, word stems, synonyms, paraphrases, and misspellings. Every stored segment was read, and each segment expressing the query's intended topic was labeled relevant. Four additional queries cover topics absent from the library.

On December 29, 2026, the offline lexical engine (`signseek/search_engine.py`) was upgraded with broader stopwords, stem-deduplicated query terms, IDF-weighted sublinear normalization for full-sentence queries, bigram boosts, expanded domain synonym groups, and a nearest-moment `fallback` pass for partial hits below the primary score floor.

| Search | Queries | P@1 | Hit@3 | Recall@3 | MRR@10 |
| --- | ---: | ---: | ---: | ---: | ---: |
| SignSeek (updated lexical engine) | 20 | 95.0% (19/20) | 100.0% (20/20) | 97.5% | 0.9750 |
| SignSeek (Dec 27 baseline) | 20 | 90.0% (18/20) | 90.0% (18/20) | 85.0% | 0.9000 |
| Literal substring baseline | 20 | 30.0% (6/20) | 30.0% (6/20) | 30.0% | 0.3000 |

P@1: the first result is relevant. Hit@3: at least one of the first three results is relevant. Recall@3: average fraction of all relevant segments found in the first three results. MRR@10: average reciprocal rank of the first relevant result within the first ten, or zero if none. The baseline returns segments containing the literal query, in library order.

| Category | Queries | P@1 | Hit@3 | Recall@3 |
| --- | ---: | ---: | ---: | ---: |
| Exact | 5 | 100.0% | 100.0% | 100.0% |
| Token | 4 | 100.0% | 100.0% | 100.0% |
| Stem | 4 | 100.0% | 100.0% | 100.0% |
| Synonym | 2 | 100.0% | 100.0% | 75.0% |
| Paraphrase | 2 | 50.0% | 100.0% | 100.0% |
| Fuzzy | 3 | 100.0% | 100.0% | 100.0% |

Both previously failing paraphrase queries now retrieve relevant passages within the top 3: `school` ranks the education segment at #1, and `kids` ranks the stress-response segment at #2 (behind another segment that also discusses both "children" and "youth").

All 4 negative queries returned no matches (`total_matches = 0`, `fallback = false`). Median local search time was 1.898 ms per query (one run per query).

### Full-sentence and paraphrase development set (`data/search_benchmark_dev.json`)

To evaluate full-sentence questions (7), everyday paraphrases (4), and the bundled live IRIS 5 signed-query sentence (1), plus 3 out-of-corpus negative queries without modifying the frozen 20-query benchmark, a 12-query development set was written on December 29, 2026 alongside the stopword and synonym-table expansions. Because the synonym entries were written with these query patterns in mind, scores on this development set measure in-distribution coverage rather than unseen generalization.

| Search | Queries | P@1 | Hit@3 | Recall@3 | MRR@10 |
| --- | ---: | ---: | ---: | ---: | ---: |
| SignSeek (development set) | 12 | 83.3% (10/12) | 100.0% (12/12) | 90.3% | 0.9167 |
| Literal substring baseline (development set) | 12 | 0.0% (0/12) | 0.0% (0/12) | 0.0% | 0.0000 |

| Development category | Queries | P@1 | Hit@3 | Recall@3 | MRR@10 |
| --- | ---: | ---: | ---: | ---: | ---: |
| Question | 7 | 71.4% | 100.0% | 88.1% | 0.8571 |
| Paraphrase | 4 | 100.0% | 100.0% | 100.0% | 1.0000 |
| Signed sentence | 1 | 100.0% | 100.0% | 66.7% | 1.0000 |

All 3 negative queries (`cooking pasta recipe`, `car engine oil change`, `stock market investing`) returned no matches (`total_matches = 0`, `fallback = false`). Median local search time on the development set was 5.658 ms per query.

For continuity, the previous 15-query live-transcript benchmark was also run unchanged on the new library: 33.3% P@1, 30.0% Recall@3, and 0.3333 MRR@10. Most of its queries referred to videos that are no longer in the library. The still earlier placeholder-transcript benchmark scores 0% on the new library. These historical results are not comparable measures of improvement.

**Limitations:** both sets are small benchmarks over 46 segments across four videos. Queries and relevance labels were written by project reviewers who had seen the stored transcripts, the 12-query development set was co-developed with the synonym table (not an independent held-out test), and the search engine was not tested with independent users. Relevance refers to the stored text, not necessarily to what was signed. The scores should not be compared directly with the previous library's scores because both the library and the queries changed.

## Angle 3 — Live IRIS 5 Latency, Cost, and Transcript Coverage

Costs below are calculated from billed input seconds at $0.30/min for `iris.5.gaze` and $0.125/min for `iris.5.glance`.

| Request | Model | Billed input (s) | Latency (s) | Cost (USD) | Nonempty transcript |
| --- | --- | ---: | ---: | ---: | --- |
| NWS lightning safety | `iris.5.gaze` | 75.642 | 53.29 | $0.3782 | Yes |
| FCC captioning | `iris.5.gaze` | 69.400 | 26.49 | $0.3470 | No |
| FCC redundant segment fallback | `iris.5.gaze` | 6.600 | 16.26 | $0.0330 | No |
| FCC redundant segment fallback | `iris.5.gaze` | 6.800 | 15.07 | $0.0340 | No |
| FCC redundant segment fallback | `iris.5.gaze` | 13.000 | Not recorded | $0.0650 | No |
| Travis ASL alphabet | `iris.5.gaze` | 45.145 | 39.13 | $0.2257 | Yes |
| Initial signed search: NWS excerpt | `iris.5.glance` | 10.010 | 24.89 | $0.0209 | Yes |
| NWS lightning safety, cropped | `iris.5.gaze` | 75.642 | 56.19 | $0.3782 | Yes |
| The Deaf Community | `iris.5.gaze` | 47.881 | 43.54 | $0.2394 | Yes |
| Deaf culture intro | `iris.5.gaze` | 69.536 | 45.65 | $0.3477 | Yes |
| The Tortoise and the Hare | `iris.5.gaze` | 143.443 | 73.25 | $0.7172 | Yes |
| CDC Parents Supporting Children | `iris.5.gaze` | 262.896 | 77.87 | $1.3145 | Yes |
| Signed search: Deaf vs deaf excerpt | `iris.5.glance` | 8.008 | 22.32 | $0.0167 | Yes |
| Signed search: Deaf culture Acquisition excerpt | `iris.5.glance` | 10.010 | 24.21 | $0.0209 | Yes |

Indexing the four current library videos used 425.458 input seconds, took 206.20 s in total (39.13–77.87 s per video), and cost $2.1273. Latency is a single measurement per request and includes upload and polling.

The initial run used 4.415 credits ($1.1038), including $0.1320 for three empty FCC fallback requests. The client no longer performs that automatic fallback. Rebuilding the library used **12.139 credits ($3.0348)** across 7 requests. Usage reported by Sign-Speak through December 27 was **16.554 credits ($4.1385)**, or 844.013 input seconds across 14 requests.

### Signed search

The initial signed search used a 10-second excerpt of the NWS video and retrieved the overlapping opening segment of that same video. IRIS 5 returned "Can it be raining? Can it be lightning?"

Two new signed searches used clips from videos outside the rebuilt library. The table below preserves the historical December 27 baseline search results alongside re-measured counts using the updated December 29 lexical engine on the same stored IRIS 5 recognitions:

| Query clip | IRIS 5 recognition | Dec 27 baseline result | Updated Dec 29 search result |
| --- | --- | --- | --- |
| Deaf vs deaf, 0–8 s | In 1972, a man from Hong Kong named James Wood explained the terminology about Deaf people. | No matches | 4 matches (first is Deaf culture intro at 19.253 s, matching "Deaf people") |
| Deaf culture Acquisition, 0–10 s | Deaf culture, in the past, came from Deaf schools and Deaf clubs, where people came together and built up Deaf culture. | 4 matches; first is Deaf culture intro at 0.701 s | 8 matches; first is Deaf culture intro at 0.701 s |

The second clip is bundled as `sample_media/deaf_culture_acquisition_query.mp4`. Its first result is "Deaf culture is made up of beliefs, behaviors, arts, literature, traditions, values, and shared experiences." The other results are in The Deaf Community, including the incorrect segment "It's not related to Deaf culture." The query video and both Deaf-culture library videos feature the same signer. This is one successful example, not a signed-search accuracy benchmark.

### December 29 signed-search timing

These runs compared the previous build with the updated build on the same day. The regular-path clips were 8-second 1280×720 excerpts from two library videos. The updated build used excerpts starting 0.3 s later, so each was a new job, and downscaled them to 480 px high. Times run from the request to the result.

| Excerpt | Previous build (s) | Updated build (s) | Matches before → after |
| --- | ---: | ---: | ---: |
| Deaf culture intro, from 0:05 | 26.44 | 24.93 | 0 → 1 |
| Deaf culture intro, from 0:20 | 24.71 | 24.05 | 1 → 5 |
| CDC Parents Supporting Children, from 1:40 | 26.15 | 24.23 | 1 → 2 |

Real-time recognition (`iris.5.glance`, with `iris.5.glimpse` for interim text) was measured in headless Chrome from the end of the clip or take to the final text.

| Test | Frame rate | Stop to final text (s) |
| --- | ---: | --- |
| Real-time client, 3 sessions | 30 | 5.40, 3.40, 1.50 |
| Real-time client, 4 sessions | 15 | 1.13, 2.10, 1.68, 1.29 |
| App dialog, Recognize clip live: bundled Deaf culture clip, Deaf culture intro from 0:20, CDC from 1:40 | 15 | 1.3, 1.1, 1.4 |
| App dialog, simulated camera fed by sample footage, 3 takes | 15 | 1.3, 1.1, 1.4 |

All seven client sessions succeeded. Sessions were ready 2.8 to 5.4 s after they were requested, and that setup time is not included above. An earlier version held back the camera with black frames, and recognition after those frames returned unrelated text with low confidence (0.27 and 0.34). The app now sends a grey placeholder instead, which was recognized normally. No person was tested at a camera. These are small samples, not a benchmark.

Usage reported by Sign-Speak after these tests was **19.908 credits ($4.9770)**, or 1,073.136 input seconds.

### Transcript coverage

| Video | Stored segments | Nonempty segments | Time covered by nonempty segments |
| --- | ---: | ---: | ---: |
| Travis ASL alphabet | 7 | 7 | 35.3/45.1 s (78.2%) |
| Deaf culture intro | 6 | 6 | 54.5/69.5 s (78.4%) |
| The Deaf Community | 7 | 7 | 34.7/47.9 s (72.5%) |
| CDC Parents Supporting Children | 26 | 26 | 190.3/262.9 s (72.4%) |

Coverage only measures the time spans returned by IRIS 5; gaps can include pauses or missed signing.

## Angle 4 — Transcript Fidelity against Reference Text

**Method:** `scripts/fidelity.py` compares the complete concatenated IRIS 5 segment text of each video with the complete reference text. Both texts are normalized with Unicode NFKC, lowercased, and split into words; punctuation and hyphens separate words, while apostrophes within words are retained. No synonyms or stemming are applied.

- **Word error rate (WER):** minimum number of word substitutions, deletions, and insertions, divided by the number of reference words. Lower is better; WER can exceed 100%.
- **Content-word F1:** multiset overlap of words after removing the fixed stopword list in `scripts/fidelity.py`, ignoring order. Higher is better.
- **ROUGE-L F1:** similarity based on the longest common subsequence of all normalized words. Higher is better.

| Video | Reference | Reference words | WER ↓ | Content-word F1 ↑ | ROUGE-L F1 ↑ |
| --- | --- | ---: | ---: | ---: | ---: |
| Travis ASL alphabet | [Commons English captions](https://commons.wikimedia.org/wiki/TimedText:American_Sign_Language_demo_-_Travis_Dougherty.ogv.en.srt) | 61 | 26.2% | 86.3% | 81.3% |
| NWS lightning safety | [Commons English captions](https://commons.wikimedia.org/wiki/TimedText:Lightning_Safety_for_the_Deaf_and_Hard_of_Hearing_Community.webm.en.srt) | 92 | 93.5% | 12.2% | 12.2% |
| FCC captioning | No separate reference | — | — | — | — |
| NWS lightning safety, cropped | [Commons English captions](https://commons.wikimedia.org/wiki/TimedText:Lightning_Safety_for_the_Deaf_and_Hard_of_Hearing_Community.webm.en.srt) | 92 | 95.7% | 17.5% | 14.4% |
| The Deaf Community | [Commons English captions](https://commons.wikimedia.org/wiki/TimedText:Deaf_community_1.webm.en.srt) | 109 | 67.0% | 55.8% | 43.0% |
| Deaf culture intro | [Commons English captions](https://commons.wikimedia.org/wiki/TimedText:Deaf_culture_intro.webm.en.srt) | 177 | 75.1% | 50.3% | 34.9% |
| The Tortoise and the Hare | No separate reference | — | — | — | — |
| CDC Parents Supporting Children | [Official CDC transcript](https://web.archive.org/web/20221126222053/https://www.cdc.gov/socialmedia/videos/covid-19/asl/parents-supporting-children/316132-D_ParentsSupportingChildren_COVID19_ASL.pdf) | 299 | 103.3% | 39.4% | 31.3% |

The FCC video has burned-in captions but no separate caption track on Commons; those captions were not transcribed into a full reference. Its empty IRIS 5 output would give 100% WER against any nonempty reference. The Tortoise and the Hare video has no reference transcript.

**Limitations:** English captions and transcripts are themselves translations or summaries of ASL. Valid paraphrases therefore increase WER, while shared vocabulary can hide changes in meaning. The CDC reference is a concise written transcript, and the IRIS 5 output is longer. The timings of the NWS Commons captions differ slightly from the text displayed in the video. These are lexical measurements, not a review by a Deaf signer or a certified interpreter. No Deaf-user study was conducted.

### NWS cropping experiment

The cropped input kept the region `x=96, y=0, width=1032, height=1080` of the 1920x1080 frame (normalized `0.05,0,0.5375,1`). This removed most of the graphics and burned-in captions while retaining the signer in most frames. The signer panel shifts during the video, so a small amount of the right-hand panel remains in a few frames, and the signer's hand extends beyond the crop near the end.

Both requests used the same model and the same title hint. Cropping changed WER from 93.5% to 95.7%, content-word F1 from 12.2% to 17.5%, and ROUGE-L F1 from 12.2% to 14.4%. The cropped result recognized some related words, such as lightning, ten miles, and windows, but remained mostly wrong. For example, at 58.59 s it returned "The cat jumped out of the window." Each variant was run once, so normal variation between requests was not measured. NWS was therefore left out of the demo library.

Sign-Speak's [translation API](https://docs.sign-speak.com/api-reference/sign/translate-a-sign-language-video-to-text.md) documents `hint` as context such as names or topic. The [inputs guide](https://docs.sign-speak.com/guides/inputs.md) does not specify a crop parameter or a required resolution. The [FAQ](https://docs.sign-speak.com/guides/faq.md) suggests about 640x480 for real-time camera input to improve speed. SignSeek already sends the video title as the default hint; no additional hint experiment was run.
