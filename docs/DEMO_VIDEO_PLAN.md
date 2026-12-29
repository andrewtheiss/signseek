# SignSeek demo video plan

How to make a video that proves SignSeek works, without depending on Andrew signing well.
Narration wording lives in `docs/DEMO_SCRIPT.md`; this file covers what to film, how, and what must stay honest.

Written Dec 29, 2026. Deadline: Thu Dec 31, 8:59 PM PT. Nothing here has been recorded, uploaded, or sent to anyone.
Updated Dec 29 with the coordinator's live real-time measurements (see "Numbers you may and may not claim").

## What the video has to do

- Rules: 3 minutes or less, public or unlisted on YouTube or Vimeo, "showing the project working", no third-party copyrighted material without permission. Target **2:30**, export no longer than 2:50.
- Judges "may rely on the submitted materials and do not have to test every feature", so the video also carries much of the technical score, not only the 10% for presentation.
- Open with signed search. It is the feature no one else has and the one a judge is least able to try alone.
- A Deaf judge must be able to follow it with the sound off.

## The hard part: Andrew is not a fluent signer

Options, weighed:

| Option | For | Against | Decision |
| --- | --- | --- | --- |
| **A. A clip of a real signer, recognized live** with **Recognize clip live** (real-time path) | Fluent signing. A real, new IRIS 5 recognition with the measured time on screen. Does not depend on Andrew's signing. Never touches the saved-result cache. The same mechanism (a video played into a live session) worked in 7 of 7 live test sessions. | It is a clip, not a person at a camera, and must be described that way (the label says "chosen clip"). The dialog itself still needs its own check before filming. Needs footage we are allowed to use. | **Hero shot.** |
| **B. The same kind of clip, sent the regular way** (**Search with clip**) | Works without the real-time flag. | About 22 to 24 seconds of waiting (measured Dec 27). A clip that was recognized before is replayed as **Saved**, so it needs a clip that has never been sent. | First fallback. |
| **C. The one-click signed example** (**Try a signed example**) | Always works, costs nothing, needs no key or camera. It is also exactly what a judge will click. | Not live. Must be shown and described as a saved result. | Short supporting shot, and last-resort fallback. |
| **D. Andrew signs a few simple signs or fingerspells** | Shows the real camera flow: mirrored preview, countdown, progress bar. | He is a beginner. Recognition may be wrong, and a hearing developer's shaky signing as the centerpiece undercuts the "built for Deaf users" story. Whether IRIS 5 handles short fingerspelling well is untested. | Optional 6 to 8 second insert, only if 3 of 3 rehearsal takes are recognized correctly. Caption must say he is a beginner. Never the hero. |
| **E. A Deaf or fluent signer at the camera** | The strongest version: a real user, real camera, live result. Could also supply a feedback quote. | Requires Andrew to reach out (builders contact nobody), written consent, and scheduling within two days. | Use if someone agrees by **Wed Dec 30, noon PT**. Otherwise skip without regret. |

**Recommendation: A as the hero, C as a 10-second supporting shot, D or E only if they are ready in time.**

If a volunteer can't join a session, they can still record two or three short clips on a phone (landscape, plain background, face and both hands in frame, 5 to 10 seconds each) and send them with written consent. Those clips then go through option A, and the caption credits the signer by the name they choose.

## Live versus saved: what the labels mean on camera

The app labels every signed-search result. The video must show the label, uncropped.

| Label on screen | What happened | Can the video call it "live"? |
| --- | --- | --- |
| `Live IRIS 5 · real time (model)` | Camera streamed to IRIS 5; result just arrived. | Yes. |
| `Live IRIS 5 · real time · chosen clip (model)` | A video clip was played into a live IRIS 5 session; result just arrived. | Yes, as "live recognition of a clip". Do not say or imply someone is signing at the camera. |
| `Live IRIS 5 (model)` | A recording or clip was uploaded and IRIS 5 ran a new job. | Yes, but do not call it "real time". It takes about 22 to 24 seconds. |
| `Saved IRIS 5 result (model)` | An earlier result for the same clip was replayed. Nothing was sent. | **No.** Say "saved result". |

Things that will catch you out:

- **A clip already in `data/iris_cache.json` is replayed as Saved** when uploaded with **Search with clip**. That includes the bundled `sample_media/deaf_culture_acquisition_query.mp4`. For a live result, use a clip that has never been sent, or use the real-time path.
- **The real-time path does not use the cache.** **Recognize clip live** runs a new recognition every time, even for the bundled clip, and uses a little credit each time.
- **Deleting the cache does not make an old clip live again.** The request key is derived from the clip, so Sign-Speak returns the existing job for as long as it keeps it (30 days). The app now detects that reply and labels it **Saved**, with a note that the clip was sent and Sign-Speak returned the earlier result. Cut a different excerpt instead.
- **A regular request made after a failed live attempt can come back Saved.** The note then says some of the clip may already have been sent. It is still not a live result; do not film it as one.
- **The camera picture is only sent while a take is being recorded.** The live session is opened when the camera is turned on, but it carries a plain grey placeholder until the countdown ends, and again from Stop or Cancel. If the video says anything about privacy, say exactly that.
- **Try a signed example never calls IRIS 5**, with or without a key. It is always Saved.
- The real-time text for a clip may differ from the saved text for the same clip. Rehearse and use what actually appears.

## Numbers you may and may not claim

| Claim | Status |
| --- | --- |
| Regular signed search took 24.21 s for a 10 s clip and 22.32 s for an 8 s clip | Measured Dec 27 (`EVALUATION.md`). |
| Sign-Speak's published median for real time, stop to final text, is 1.91 s for `iris.5.glance` | Sponsor's figure, not ours. Say "Sign-Speak reports". |
| Real-time recognition worked in 7 of 7 live test sessions | Measured by the coordinator with SignSeek's real-time client in headless Chrome against the real Sign-Speak service, playing a video clip into the session (reported Dec 29). Seven sessions is a small sample: say "7 of 7 test sessions", not "always". |
| Real time, stop to final text, at 15 fps: 1.13 s, 2.10 s, 1.68 s, 1.29 s | Same test, four sessions. You may say "between 1.1 and 2.1 seconds in our four tests at 15 fps". Do not quote an average or a median as if it were a benchmark. |
| Real time, stop to final text, at 30 fps: 5.4 s, 3.4 s, 1.5 s | Same test, three sessions. This is why the app now recognizes at 15 fps by default. Only mention it if the video explains that choice. |
| A live session is ready about 2.8 to 5.4 s after it is requested | Same test. This wait happens when the camera is turned on (or when **Recognize clip live** is pressed), before any signing. It is not part of the stop-to-final time, and the video must not hide that it exists. |
| "About 2 seconds instead of 24" | Allowed only in this form: regular upload took 22 to 24 s (Dec 27); real time took 1.1 to 2.1 s from stop to final text in four tests at 15 fps (Dec 29). They were different clips and different runs, so say "in our tests", and show the number from the take being filmed. |
| The time shown in the banner during a filmed take ("The result arrived N s after...") | Always allowed: it is measured in that take. Prefer it over any number in this table. |
| Merged build, **Recognize clip live** through the real dialog: 1.3 s, 1.1 s, 1.4 s | Measured Dec 29 in headless Chrome on three clips. All three stayed on the real-time path. |
| Merged build, camera flow with a simulated camera fed by sample footage: 1.3 s and 1.1 s | Measured Dec 29 in headless Chrome. This checks the plumbing only. |
| Real-time time for a person signing at a camera | **Not measured.** Make no camera-specific speed claim unless a filmed camera take shows one. |
| Merged build, regular path on three 8 s clips: 24.9 s, 24.0 s, 24.2 s | Measured Dec 29. The previous build took 26.4 s, 24.7 s and 26.1 s on nearly the same excerpts. |
| The bundled signed example lands on "Introduction to Deaf Culture" at 0:00 | Measured Dec 27, regular path. |
| "First signed-video search" | Do not claim. Retrieval research exists. |

## Before filming

### 1. Real-time go/no-go (by Wed Dec 30, noon PT)

The merged dialog has been tested live in headless Chrome: three clip runs and two simulated-camera runs all returned real-time results. It has not been run on Andrew's machine in a normal Chrome window, so run this check there once before filming.

Start the server with the key and `SIGNSEEK_REALTIME=1` (recognition runs at 15 fps unless `SIGNSEEK_REALTIME_FPS` says otherwise; leave it alone). In **Sign to Search**, choose the bundled clip and press **Recognize clip live**. Pass if, five times in a row:

- the status moves on from "Connecting to live recognition…" in under 15 seconds (the tests saw 2.8 to 5.4 s),
- "Live text so far" updates while the clip plays,
- the final text arrives and the banner shows a time (the tests saw 1.1 to 2.1 s at 15 fps),
- no run falls back to "Sending the clip the regular way".

Also do one camera take on the computer you will film with. Turn on the camera, wait for "Live recognition: ready", press **Start signing**, sign or wave for a few seconds, then **Stop and search**. Pass if "Live text so far" updates and a final text arrives with the `Live IRIS 5 · real time` label. If the take ends with unrelated text or "didn't recognize any signing" twice in a row while the clip path works, treat the camera path as not ready: use option A only, and tell the builder.

If the clip path fails, film the regular-path version of the hero shot (see "If real time is not ready").

### 2. Pick the query clips

Only one clip has a known good result today:

| Clip | Recognized text (regular path, Dec 27) | Result |
| --- | --- | --- |
| `sample_media/deaf_culture_acquisition_query.mp4` (first 10 s of "Deaf culture Acquisition", CC BY 3.0, Tyler Hetu) | "Deaf culture, in the past, came from Deaf schools and Deaf clubs, where people came together and built up Deaf culture." | 8 matches; first is "Introduction to Deaf Culture" at 0:00 |
| First 8 s of "Deaf vs deaf" (CC BY 3.0, Tyler Hetu) | "In 1972, a man from Hong Kong named James Wood explained the terminology about Deaf people." | 4 loose matches on "Deaf people". Do not use. |

For the hero shot through the real-time path, the bundled clip is fine (real time is always a new recognition). On Dec 29 it returned "Including Deaf culture, how did Deaf schools and Deaf clubs come together to form Deaf culture?" and landed on "Introduction to Deaf Culture".
Cut more candidates so the video isn't riding on one clip, and so the regular-path fallback has clips that have never been sent (step 3 explains why it needs more than one):

```bash
# Later excerpts from the same source video, as far as it is long enough
# (download the original from the link in sample_media/LICENSES.md).
# Each one starts at a different time, so each is a different clip to IRIS 5.
ffmpeg -ss 00:00:12 -t 8 -i Deaf_culture_Acquisition.webm -an -vf "scale=-2:360" -c:v libx264 -crf 20 -pix_fmt yuv420p query_b.mp4
ffmpeg -ss 00:00:22 -t 8 -i Deaf_culture_Acquisition.webm -an -vf "scale=-2:360" -c:v libx264 -crf 20 -pix_fmt yuv420p query_c.mp4
ffmpeg -ss 00:00:32 -t 8 -i Deaf_culture_Acquisition.webm -an -vf "scale=-2:360" -c:v libx264 -crf 20 -pix_fmt yuv420p query_d.mp4
```

Keep each clip at 5 to 10 seconds (the app refuses anything over 20) and keep the whole signer in frame. These new excerpts are untested: what IRIS 5 will make of them is unknown until rehearsal.

### 3. Rehearse and write down every run

**Real-time path (the plan):** run each candidate three times with **Recognize clip live**. Every run is a new recognition, so rehearsing does not use anything up. Do not film a clip that only worked once.

**Regular path (the fallback):** a clip can be recognized live exactly once. Every later upload of the same file comes back **Saved**, from this server or from Sign-Speak. So the rehearsal and the filmed take cannot use the same file:

- Cut **two** excerpts for the fallback (for example `query_b.mp4` and `query_c.mp4` in step 2). They must differ in content, not only in file name: a different start time or length.
- Rehearse the regular path with `query_b.mp4` once, to see the flow and the timing. After that it is spent: it will only ever show Saved.
- **Keep `query_c.mp4` unsent.** Do not upload it, preview it through **Search with clip**, or run it through any script. Its first upload is the filmed take, and there is no second take with it.
- Because that take cannot be rehearsed, its recognized text is unknown until the camera is rolling. Lower the risk by cutting it from the same passage and signer as a clip that rehearsed well, and have one more unsent excerpt ready (`query_d.mp4`) in case the first one lands badly.
- Trying an unsent clip on the real-time path first is safe: real time never touches the saved results, so the clip stays unsent for the regular path.

Fill this in for every run:

| Clip | Path | Recognized text | Top result | Time shown | Label shown | Spent for the regular path? | Use? |
| --- | --- | --- | --- | --- | --- | --- | --- |
| | | | | | | | |

Cost: a 10-second query is about $0.02 at the `iris.5.glance` rate ($0.125 per minute). Thirty rehearsal runs are about $0.65.

The server starts at most 6 live sessions a minute and 40 an hour, and the camera flow opens a new one for each take. If rehearsals hit "Too many real-time sessions", wait a minute or raise `SIGNSEEK_REALTIME_MINTS_PER_HOUR`. After a live session fails, a camera take made within the next 20 seconds is recorded and sent the regular way instead of opening another session; wait a moment before retrying, or close and reopen the dialog. A Sign-Speak account also allows 2 live sessions at once by default, so keep only one SignSeek tab open.

### 4. Protect the data

- Copy `data/library.json` and `data/iris_cache.json` somewhere safe. The correction shot edits the library.
- Do not run `scripts/seed_samples.py`.

### 5. Footage permissions (needs Andrew's decision)

- The rules require that ASL video is "used with the consent or authorization of the people in it". The bundled footage is openly licensed or US public domain, which covers copyright. Whether that also satisfies the consent rule is an open question for Sign-Speak. Ask them, or use footage from a signer who gave written consent.
- "American Sign Language Manual Alphabet Demo" is CC BY-SA 3.0 (ShareAlike). Showing it inside the video may put conditions on the video itself. Simplest: keep that video off camera and use the CC BY and public-domain videos for every shot.
- Credit every clip shown, on screen and in the video description: title, author, license, link, and "trimmed and resized".
- No music. It avoids rights questions and nothing in the video should need sound.

## Shot list (2:30)

Record each shot as its own file, two or three good takes. Caption text below is a placeholder; take the final wording from `docs/DEMO_SCRIPT.md`.

| # | Time | What to film | Must be visible | Live or saved |
| --- | --- | --- | --- | --- |
| 1 | 0:00–0:06 | The app's first screen with the library. One caption: the problem in a sentence. | Library list, search box, example chips | n/a |
| 2 | 0:06–0:40 | **Hero.** Click **Sign to Search** → choose the clip → **Recognize clip live**. The signer's clip plays, "Live text so far" fills in, the clip ends, the banner appears, and the page jumps into a different video at the matching moment and plays. | The stage label "Live recognition of a chosen clip"; the banner `Live IRIS 5 · real time · chosen clip`; the line "The result arrived N s after the clip ended"; the match landing | **Live** |
| 3 | 0:40–0:50 | Click **Try a signed example**, then **See results**. Caption: judges can replay this saved result in one click, with no key and no camera. | The badge `Saved IRIS 5 result`; the note "Nothing new was sent to Sign-Speak" | **Saved**; say so |
| 4 | 0:50–1:15 | Typed search. Click the chip **social media** (lands in the CDC video at 2:49). Turn on **Loop Clip** and pick **0.75x**. | Result jumping across videos; loop and speed controls | n/a |
| 5 | 1:15–1:40 | Correct a wrong line in the page, then search for a word from the correction and land on it. | Before and after text; the "Edited" badge; the new search hit | n/a |
| 6 | 1:40–1:58 | Save a moment and open its share link. | The saved moment; the link reopening at the timestamp | n/a |
| 7 | 1:58–2:20 | How IRIS 5 is used, as plain text on screen: library videos → `iris.5.gaze`; signed questions → `iris.5.glance`, live over WebRTC. Then one limitation: recognition is not word for word (content-word F1 39% to 86% on these four videos), which is why corrections exist. | The limitation, in the captions | n/a |
| 8 | 2:20–2:30 | Credits: footage titles, authors, licenses; "Built during the IRIS 5 Hackathon"; signer credit if a volunteer took part. | Credits readable for at least 5 seconds | n/a |

Rules for shot 2:

- **No cut between the clip ending and the result appearing.** The latency line is only believable in one continuous take.
- You may trim the wait before the clip starts playing ("Connecting to live recognition…", about 3 to 5 seconds in the live tests). If it is trimmed, the caption must not suggest the whole flow took only the stop-to-final time: say "result N seconds after the clip ended", never "N seconds from click to result".
- If the label on screen is anything other than `Live IRIS 5 · real time · chosen clip`, the take fell back. Do not use it as the hero; run it again.
- Captions say "a clip of a signer" and name the signer in the credits. Never "I signed".

Optional inserts:

- **D (Andrew at the camera):** replaces shot 3. Show **Turn on camera**, the mirrored preview, the 3-2-1 countdown, a short sign, **Stop and search**. Caption: "I'm a beginner signer." Include only if it passed rehearsal 3 of 3.
- **E (volunteer at the camera):** replaces the clip in shot 2. The label becomes `Live IRIS 5 · real time`. Film the screen and, if they agree, a small picture-in-picture of them signing.

### If real time is not ready

Film shot 2 on the regular path with a clip that has never been sent:

- Choose the clip → **Search with clip**. The status line counts the seconds ("Recognizing with IRIS 5… 12 s").
- In editing, speed up the wait and put "sped up 8×" on screen for exactly that stretch. Keep the counting status line visible.
- The banner will read `Live IRIS 5 (iris.5.glance)` and "It took N s". The caption says the real number. Do not use the words "real time".
- Use the excerpt that was kept unsent (step 3). Its first upload is the take. If the banner reads `Saved IRIS 5 result`, that file had been sent before: stop, and use the spare unsent excerpt.
- Do not do a second take with the same clip: it will come back as Saved.

### If the API is down or credit is gone

Use **Try a signed example** as shot 2. The caption says: "This is a saved IRIS 5 result recorded on Dec 27. Live recognition took 24 seconds then." It is weaker, and it is true.

## Captions and voice

- **Burned-in captions carry everything.** Every fact is in text on screen. Large (about 44 px at 1080p), high contrast, at most two lines, each on screen for at least 1.5 seconds.
- Put captions in a band that does not cover the signed video, the "Live text so far" box, or the result banner. Easiest: record the browser in the top 960 pixels and keep a 120-pixel caption band below it.
- **Voiceover is optional.** If used, it says exactly what the captions say. Nothing may exist only in the audio.
- Also upload the caption file to YouTube so the text is selectable and translatable.
- The rules allow presenting in ASL. Andrew should not sign the presentation himself. If a fluent volunteer offers a signed introduction, it would be a strong opening, but the plan does not depend on it.

## Recording settings

OBS Studio on Windows:

- Canvas and output 1920×1080, 30 fps.
- Record to MKV (survives a crash), then File → Remux Recordings to MP4. Hardware encoder at CQP 18 to 20, or x264 at CRF 18.
- One Window Capture of a clean Chrome profile: no extensions, bookmarks bar hidden, one tab.
- Browser zoom 125% so the labels are readable on a phone. Check that the banner, player and match list fit without scrolling; drop to 110% if not.
- No audio sources unless recording voiceover (then the microphone only).
- Windows: Do Not Disturb on, taskbar hidden, other apps closed, pointer one size larger.
- If OBS is trouble, the Snipping Tool recorder (Win+Shift+R) or Xbox Game Bar (Win+Alt+R) is good enough.

Keep off screen:

- The terminal where the API key is set, and any `.env` file.
- Browser DevTools. The Network tab shows the one-session client secret during a real-time call.
- `data/api_telemetry.jsonl` and the Sign-Speak dashboard, unless reviewed first.

Editing: Clipchamp or DaVinci Resolve, 1080p H.264 at 10 to 12 Mbps.

## Honesty checklist before export

- [ ] Every signed-search result shows its label, uncropped, long enough to read.
- [ ] Nothing labeled Saved is described as live. Nothing sent the regular way is described as real time.
- [ ] No cut between "stop" (or the clip ending) and the result in a shot that shows a latency number.
- [ ] Any sped-up stretch says so on screen.
- [ ] Captions never say or imply Andrew signed a clip that someone else signed.
- [ ] The recognized text on screen is what IRIS 5 returned in that take. No retyped or corrected query passed off as recognition.
- [ ] One limitation is stated.
- [ ] Every clip shown is credited, and its use is covered by the permissions decision above.
- [ ] No keys, secrets, email addresses, or unrelated windows are visible in any frame.

## Upload checklist

- [ ] Length 2:50 or less in the exported file.
- [ ] YouTube visibility **Unlisted** (Private cannot be opened by judges). Not made for kids. Embedding allowed.
- [ ] Description: what SignSeek is, how to try it, footage credits with license links.
- [ ] Open the link in a private window and on a phone; check the captions are readable.
- [ ] Upload by **Thu Dec 31, noon PT**. HD processing takes time, and the entry cannot be edited after it is submitted.
- [ ] Paste the link into the submission draft's Demo video field.

## Schedule

| When (PT) | What |
| --- | --- |
| Tue Dec 29 | Real-time check in the dialog on Andrew's computer with the key (it passed in headless Chrome). Cut candidate clips, including two that stay unsent. Decide on outreach and on the consent question. |
| Wed Dec 30, by noon | Real-time go/no-go. Volunteer yes/no. Rehearsal table filled in. |
| Wed Dec 30, afternoon | Film all shots. Keep the raw files. |
| Thu Dec 31, morning | Edit, caption, run the honesty checklist, export. |
| Thu Dec 31, noon | Upload unlisted and verify the link. |
| Thu Dec 31, by 6:00 PM | Submit, leaving three hours before the 8:59 PM deadline. |

## Decisions needed from Andrew

1. Ask Sign-Speak whether openly licensed footage meets the consent rule, or replace it with consented footage.
2. Whether to invite a Deaf or fluent signer (option E, or phone clips for option A), and who.
3. Rehearsals should cost about $1 of IRIS 5 credit. Andrew already approved spending what live testing needs.
4. Whether to include the beginner-signer insert (option D) if it passes rehearsal.
5. Voiceover or captions only.
