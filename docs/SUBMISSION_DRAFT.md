# SignSeek | IRIS 5 Hackathon draft

**Unsubmitted.** [Form](https://www.sign-speak.com/hackathon#submit) · [Official rules](https://www.sign-speak.com/hackathon/rules) · Deadline December 31, 2026 at 8:59 PM Pacific. Submission is final. The text below describes the merged build. Andrew should verify each feature before copying.

## Your name

Andrew Theiss

## Email

[Andrew’s registration email]

## Team name

[Leave blank if solo]

## Collaborators

[Leave blank if solo. Otherwise enter each collaborator’s name and email on a separate line.]

## Project name

SignSeek

## Short description

Search your ASL videos by signing or typing, then jump straight to the moment you want to watch again.

## What problem does it solve, and who is it for?

A Deaf student remembers how a teacher signed an idea, but the explanation could be anywhere in several recordings. Finding it can mean scrubbing through a whole class, and a text search assumes the student knows which English words to try. SignSeek lets a student begin with a short signed clip or a typed question. It finds passages in the original videos, where the student can see the signer’s expression and movement, loop a difficult section, slow it down and save a moment under a name they choose. A learner or teacher can correct a missed translation and immediately find the passage by the corrected words.

## Which parts are new?

I built SignSeek during the submission period, starting December 24, 2026. All of the application work is new. I built the IRIS 5 indexing and signed-query flows, including real-time WebRTC search, motion-based pause detection, signer cropping, local search and the playback timeline. I also built transcript review, correction protection during reindexing, saved moments, timestamp links, caption and note exports, and evaluation tools. Sign-Speak provides the recognition models. The application uses existing open-source software including FastAPI, OpenCV and FFmpeg. The source videos and reference captions are third-party materials credited in sample_media/LICENSES.md.

## Working prototype

[PROTOTYPE URL — free download with install steps available through January 5, 2027]

## Demo video

[DEMO VIDEO URL — public or unlisted YouTube or Vimeo, three minutes or less]

## How is Sign-Speak's technology integrated?

The Python server sends video to POST /v1/sign/translations and polls GET /v1/sign/translations/{id}. IRIS 5 gaze returns English text and timestamps for the library. New videos up to 180 seconds go in whole by default. Longer uploads can use clips cut at low-motion pauses. Users can crop to the signer. Larger inputs go through /v1/files and the server requests deletion afterward. For signed search, IRIS 5 glance translates a short ASL clip. With real time on, the server mints a one-session client secret and the browser streams video over WebRTC, showing interim text while signing. SignSeek ranks local passages against that text and seeks to the matching time in the original video. The API key stays on the server. A cache keyed by media bytes, model and hint lets judges replay a labeled saved example without using credits.

## Technical verification

The sponsor can compare the December 27 API usage records with data/live_iris5_evidence.json. Match the job IDs in data/library.json to the completed gaze jobs for four videos totaling 425.46 input seconds. The separate ten-second Deaf culture Acquisition query used glance, job slrtx_48ac3cecee344071a28f93f3dd42a590. Its REST request took 24.21 seconds. On December 29, real-time recognition returned 1.1 to 1.4 seconds after three test clips ended. The saved result located a passage near the start of Introduction to Deaf Culture. EVALUATION.md includes the unsuccessful trials and transcript errors. To reproduce retrieval, extract the download, run run.bat on Windows or sh run.sh on macOS/Linux, open http://127.0.0.1:8000 and try the saved signed example. Search for “social media” to check a second jump near 2:50 in Parents Supporting Children.

## Code repository link

[Optional. Leave blank unless an approved repository is accessible to judges.]

## How easy was the Sign-Speak API to use?

**Proposed 4 out of 5 — Andrew to confirm.** Native timestamps made indexing straightforward. Polling asynchronous jobs, handling large uploads and keeping a signed query responsive took extra work. Select just the number on the form.

## What worked well?

The timed segments let me link a search result to the exact video passage. Job IDs and input-second usage made it possible to check the library against the original recognition runs and account for unsuccessful attempts.

## What should we improve?

Please add a short signed-search example showing when to use REST or WebRTC, how to show progress and how to handle an empty translation. My ten-second query took about 24 seconds over REST. A worked example with timing for each step would have helped me choose a path sooner.

---

### Andrew’s checks before submitting

- Decide how to disclose AI assistance. Describe which parts you designed, implemented and verified, and what the AI tools contributed.
- **Signer consent or authorization is unresolved.** Rule §4 covers ASL video and other personal data. Verify and document permission for everyone shown in the four library videos and separate query, including API processing and demo use. [Media licenses](../sample_media/LICENSES.md) document copyright only. Replace or remove uncleared footage and review derived material before distribution. Update the figures, examples and credits if the set changes.
- Confirm eligibility, authorship, collaborators, new-work dates, funding and the rating. Check the actual shipped features, saved/live labels and job evidence. WebRTC is off by default and needs a key plus `SIGNSEEK_REALTIME=1`.
- Replace both URLs. Check free access in a clean environment through January 5, 2027. Verify the captioned video, permissions and credits, test the exact release and keep that version available for judging. No API credentials belong in the download.
