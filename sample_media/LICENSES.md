# Sample ASL Media Licenses & Provenance

## Signer authorization is pending verification

The [hackathon rules, §4](https://www.sign-speak.com/hackathon/rules) require consent or authorization from the people whose ASL video or personal data the project uses. This file records copyright provenance only. It does not establish that authorization for any of the four library videos or the separate signed-search excerpt.

Before further API processing, distribution, demo recording or submission, document the basis for each person's authorization, including the intended uses under the [Sign-Speak customer terms](https://www.sign-speak.com/legal/customer). Keep private records outside the download. Remove or replace uncleared footage, review related outputs, and update the library, cache, evidence, credits and demo together. Retain attribution, change notices and applicable ShareAlike terms for any authorized copies.

All sample ASL videos included in `sample_media/` are open-licensed or US federal government public-domain works. Sources and licenses were checked on Wikimedia Commons on December 27, 2026.

## Demo library

| Local File | Duration | Resolution | Source | License | Attribution |
| --- | --- | --- | --- | --- | --- |
| `travis_asl_demo.mp4` | 45.1s | 960x540 | [Wikimedia Commons](https://commons.wikimedia.org/wiki/File:American_Sign_Language_demo_-_Travis_Dougherty.ogv) | CC BY-SA 3.0 Unported ([License](https://creativecommons.org/licenses/by-sa/3.0/)) | Travis Dougherty / Fuzheado via Wikimedia Commons |
| `deaf_culture_intro.mp4` | 69.5s | 1280x720 | [Wikimedia Commons](https://commons.wikimedia.org/wiki/File:Deaf_culture_intro.webm) | CC BY 3.0 ([License](https://creativecommons.org/licenses/by/3.0/)) | Tyler Hetu via Wikimedia Commons |
| `deaf_community.mp4` | 47.9s | 1280x720 | [Wikimedia Commons](https://commons.wikimedia.org/wiki/File:Deaf_community_1.webm) | CC BY 3.0 ([License](https://creativecommons.org/licenses/by/3.0/)) | Tyler Hetu via Wikimedia Commons |
| `cdc_parents_supporting_children.mp4` | 262.9s | 1280x720 | [Wikimedia Commons](https://commons.wikimedia.org/wiki/File:ASL_Video_Series-_Parents_Supporting_Children.webm) | Public domain (US federal government, 17 U.S.C. § 105) | Centers for Disease Control and Prevention (CDC) |

## Signed-search query clip

| Local File | Duration | Resolution | Source | License | Attribution |
| --- | --- | --- | --- | --- | --- |
| `deaf_culture_acquisition_query.mp4` | 10.0s | 640x360 | [Wikimedia Commons](https://commons.wikimedia.org/wiki/File:Deaf_culture_Acquisition.webm) | CC BY 3.0 ([License](https://creativecommons.org/licenses/by/3.0/)) | Tyler Hetu via Wikimedia Commons |

This clip is the first 10 seconds of a separate video that is not in the demo library.

## Conversion

Original `.webm` and `.ogv` downloads from Wikimedia Commons were converted to H.264 `.mp4` (`yuv420p`, `+faststart`, video only) with FFmpeg. The CDC video was resized from 1920x1080 to 1280x720; its full duration was retained. The signed-search clip was trimmed and resized. The Travis video and its converted copy remain under CC BY-SA 3.0.

## Reference texts

The English caption tracks in `data/references/*.vtt` were downloaded unchanged from the corresponding Wikimedia Commons files. The CDC reference, `data/references/cdc_parents_supporting_children.txt`, is text extracted from the CDC's official transcript, retrieved from an [archived copy](https://web.archive.org/web/20221126222053/https://www.cdc.gov/socialmedia/videos/covid-19/asl/parents-supporting-children/316132-D_ParentsSupportingChildren_COVID19_ASL.pdf); only the PDF metadata title was removed. Each reference's source is listed in `data/live_iris5_evidence.json`.

## Previously tested videos no longer bundled

These videos were removed from the demo library. Their recognition results remain in `data/live_iris5_evidence.json` and are reported in `EVALUATION.md`.

| Video | Source | License | Attribution |
| --- | --- | --- | --- |
| NWS lightning safety, and its former signed-search excerpt | [Wikimedia Commons](https://commons.wikimedia.org/wiki/File:Lightning_Safety_for_the_Deaf_and_Hard_of_Hearing_Community.webm) | Public domain (US federal government) | National Weather Service (NOAA / NWS) |
| FCC closed captioning | [Wikimedia Commons](https://commons.wikimedia.org/wiki/File:Closed_Captioning_and_the_DTV_Transition_in_ASL.ogv) | Public domain (US federal government) | Federal Communications Commission (FCC) |
| The Tortoise and the Hare | [Wikimedia Commons](https://commons.wikimedia.org/wiki/File:ASL_Literature_-The_Tortoise_and_the_Hare.webm) | CC BY 3.0 | ASLized!; translated by Bregitt Jimenez; edited by Austin Balaich |
| Deaf vs deaf (signed-search attempt only) | [Wikimedia Commons](https://commons.wikimedia.org/wiki/File:Deaf_vs_deaf.webm) | CC BY 3.0 | Tyler Hetu via Wikimedia Commons |
