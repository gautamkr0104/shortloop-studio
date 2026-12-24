# ShortLoop Studio

**One long video. A week of Shorts.**

ShortLoop Studio is a done-for-you Shorts editing service for YouTubers. Send one long video; get vertical Shorts with hooks, captions, sound and a posting plan. First two Shorts are free.

- **Live site:** https://gautamkr0104.github.io/shortloop-studio/
- **Email:** 0104.gautam@gmail.com
- **Instagram:** [@gautam_kumar_0104](https://instagram.com/gautam_kumar_0104)
- **Founder:** [Gautam Kumar](https://github.com/gautamkr0104)

## What is in this repo

```
docs/                       GitHub Pages site (static, no build step)
  index.html                Landing page: work, pricing, process, FAQ
  assets/css/styles.css     Site design system and responsive layout
  assets/js/site.js         Reveal, video and copy-email interactions
  assets/video/             Three finished sample Shorts (1080x1920, 30fps)
  assets/img/               Posters, OG image and favicon
  assets/fonts/             Bricolage Grotesque, Inter, JetBrains Mono (OFL)
toolkit/
  render_short.py           Python motion-graphics Short renderer
  scripts/s1_hooks.json     Sample 01 — "Your first 3 seconds are leaking views"
  scripts/s2_one_video.json Sample 02 — "One long video = a week of Shorts"
  scripts/s3_sponsor_pitch.json Sample 03 — "Your sponsor pitch is boring"
samples/work/               Final MP4s, posters, preview contact sheets
outreach/                   Email templates and lead tracker
```

## Pricing (launch, until 3 Jan 2027)

| Pack | Price | What you get |
| --- | --- | --- |
| Free sample | ₹0 / $0 | 2 finished Shorts from 1 long video, 48h delivery |
| Launch pack | ₹1,999 / ≈$29 | 4 Shorts, hook options, captions, sound, posting plan, 1 revision each |
| Week of content | ₹3,499 / ≈$49 | 8 Shorts from up to 2 videos, titles, descriptions, 30-day calendar |
| Channel audit | ₹499 / ≈$9 | 5 hook rewrites, 3 title ideas, 3 Short concepts, 7-day plan |
| Sponsor outreach kit | ₹1,499 / ≈$22 | Media kit + 15 personalised brand pitches sent for you |
| Monthly creator plan | ₹5,999 / ≈$79 | 12 Shorts a month from up to 3 long videos |

Indian clients pay by UPI after approving the free samples. International clients get a USD invoice (PayPal or Wise) after approval.

## Sample videos

All three samples are built from scratch in-house using the `toolkit/render_short.py` engine: script, synthetic voiceover (Microsoft Edge TTS), kinetic typography, motion layouts, word-chunk captions, original synthesized music and whooshes. **No client footage or third-party video is used in the samples.** The site states this clearly.

## Running the renderer

Requirements: Python 3.10+, Pillow, numpy, edge-tts, ffmpeg/ffprobe on PATH.

```powershell
python -m pip install pillow numpy edge-tts
python toolkit/render_short.py toolkit/scripts/s1_hooks.json samples/work/01-hooks.mp4 --poster samples/work/01-hooks-poster.jpg
```

Each script defines scenes (layout, style, kicker, voiceover line, text/items) and uses 1080×1920 at 30fps. Rendering uses up to 4 worker processes.

## Running the site locally

```powershell
python -m http.server 8765 --directory docs --bind 127.0.0.1
# open http://127.0.0.1:8765/
```

The site is plain HTML/CSS/JS. It has no cookies, no analytics and no external requests at runtime.

## Outreach

`outreach/` contains the cold-email templates, a follow-up sequence and a lead list of small Indian and international YouTubers with publicly listed business emails. Emails are sent one at a time and personalised; no bulk spam.

## Fonts

Bricolage Grotesque, Inter and JetBrains Mono are used under the SIL Open Font License and are downloaded from the Google Fonts repository.

## Contact

For a free sample, email **0104.gautam@gmail.com** with:

1. Your channel link
2. A link to one long video (or raw footage)
3. What you want the Shorts to do (views, subscribers, sponsors)
