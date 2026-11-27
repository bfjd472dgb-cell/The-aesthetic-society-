# Katie AI Studio: automated editing

Upload raw iPhone footage, describe the Reel in plain English, and get a professionally edited draft to preview, revise, approve and export.

- **Studio page:** `studio.html` (linked from the editor as **✦ AI Studio**).
- **Processing server:** `server/` (Python, FastAPI, FFmpeg, Whisper and the Claude API).

**Status:** built and tested locally. **Not deployed. No paid accounts, no costs incurred.** See "Outstanding" at the end.

## How it works

```
iPhone (studio.html)                      Private server (London)
──────────────────────                    ─────────────────────────────────────────────
1. choose brand + style, describe   ───►  job created (spending + daily limits checked)
   the Reel, confirm no patient footage
2. clips upload in 8 MB chunks      ───►  probe: length, 4K, HDR, rotation, sound
   (resumes after signal drops)
                                          ANALYSE  speech → words with timings (Whisper, on server)
                                                   fillers, retakes and pauses found
                                                   3–6 frames per clip (HDR tone-mapped)
                                                   exposure / white balance measured per clip
                                          PLAN     Claude watches the frames, reads the transcripts,
                                                   the style rules and YOUR STYLE MEMORY, and writes
                                                   the edit: best moments, story order, hook,
                                                   B-roll cutaways, zoom moves, transitions, titles,
                                                   emphasis words, grade, music, compliance flags
                                          EDIT     word-accurate cuts, "um"s and dead air removed,
                                                   jump cuts hidden with punch-ins, B-roll laid over
                                                   speech, dissolves / cream flashes, 9:16 reframe,
                                                   clips matched, brand colour grade
3. watch the draft + the AI's       ◄───  DRAFT    540×960 preview
   reasoning and flags
4. "open on the consultation line…" ───►  REVISE   Claude edits its own plan (versions kept)
5. approve                          ───►  EXPORT   1080×1920 H.264, −14 LUFS, metadata stripped;
                                                   music-free master + licensed-music mix;
                                                   preferences learned → house style
6. Save Video to Photos             ◄───           originals deleted immediately; everything after 7 days
```

**The AI makes the creative decisions; code handles the craft precision.** Claude chooses the moments, structure, B-roll, zooms, transitions, titles and look. Code makes cuts exact to the frame and word, removes pauses, hides jump cuts, times captions, matches clips and renders.

## Editing quality features

| Area | What it does |
| --- | --- |
| **Story and selection** | The AI picks the best takes (retakes detected automatically), reorders for the strongest narrative and hook, and leaves out good-but-unneeded material |
| **B-roll** | Cutaways laid **over** the speaker while their voice continues, anchored to the line they illustrate, with soft 0.2 s edges. Never over the opening hook. |
| **Zoom** | *Punch-in* (1.12× reframe, faces kept in the upper third) for key lines; *slow push-in* (smooth, rendered oversampled) for hero, emotional and establishing shots. Removing a pause inside one shot creates a jump cut; these are disguised with alternating punch-ins. |
| **Transitions** | Cut, *dissolve* (true overlap), *dip* (through black) and *cream flash*, limited per style. Luxury comes from restraint. |
| **Colour** | Per-clip exposure and white-balance **matching**, then a generated **3D LUT** per look: a filmic soft-contrast curve, lifted creamy blacks, highlights that roll off to ivory, warm/cream white balance, skin-tone protection and unification, muted greens and cyans, and taupe/cream split-toning. Finished with **diffusion** (a soft Pro-Mist glow), vignette and fine grain. iPhone HDR is tone-mapped first. |
| **Captions and type** | Word-by-word highlight or phrase captions per style, emphasis words in champagne Playfair italic, minimal serif titles and spaced-caps labels, all placed clear of the Reels/TikTok interface |
| **Audio** | Speech cleaned (rumble filter, light denoise), normalised to −14 LUFS, anti-click fades on every cut; music ducks automatically under speech |

### Editing styles (The Aesthetic Society profile)

Each style has its own pacing, B-roll density, zoom policy, transitions, captions, music direction, structure and default grade:

| Style | Grade |
| --- | --- |
| Educational talking-to-camera | Clinical Clean |
| Cinematic clinic content (never patients) | Cinematic Clinic |
| Promotional Reel | Promo Editorial |
| Launch campaign | Champagne |
| Behind the scenes | Documentary |
| Personal branding | Founder Portrait |
| Student testimonial | Documentary |
| Training video | Clinical Clean |
| Complications education | Serious & Clear |

All the grades are variations of one warm, creamy, neutral, natural-skin family. A **Society Signature** grade is also available.

### Style memory: learning your preferences

- **House-style notes:**
  - rules you add in Settings (for example "never use on-screen titles on founder videos");
  - preferences the AI infers from your change requests, shown on the draft as "I'll remember" and saved when you approve.

  Every note is visible and removable.
- **Approved references:** a summary of your last 10 approved videos (length, pacing, B-roll, zooms, transitions, grade, captions, what you asked to change).
- Both go into every new edit plan, so each video starts from your proven preferences rather than from scratch.
- Memory is kept per brand profile; nothing crosses to Nurse Katie Injectables.

## Ongoing costs: full breakdown

All prices are in US dollars, as these providers bill. Checked in November 2026; items marked † could not be confirmed from here, so check them on the provider's pricing page before you sign up.

### Per Reel (typical: 3–5 clips, 30 s finished, two revisions)

| Item | How it's charged | Typical | Worst case (10 × 2-min clips) |
| --- | --- | --- | --- |
| Claude API: first plan | Opus 5.5, $4 / $20 per million input / output tokens | $0.10–0.20 | ~$0.35 |
| Claude API: each revision | Footage context cached at about 10% of the price | $0.08–0.15 | ~$0.20 |
| Server time | performance-4x at $0.1833/h, billed per second while working; about 10–15 min per Reel including the 4K export, plus a few idle minutes before it stops | $0.04–0.06 | ~$0.15 |
| Bandwidth | Uploads free; drafts and exports downloaded (about 0.2–0.4 GB) at about $0.02/GB † | <$0.01 | ~$0.02 |
| **Total per Reel** | | **≈ $0.30–0.55** | **≈ $1.00** |

### Monthly

| Item | 10 Reels | 20 Reels | 40 Reels |
| --- | --- | --- | --- |
| Claude API | $3–5 | $6–10 | $12–20 |
| Server compute (only while working) | $0.50 | $1 | $2 |
| Storage volume, 20 GB (about $0.15/GB/month †) | $3 | $3 | $3 |
| Volume snapshots (set to minimum; see security review) † | $0–1 | $0–1 | $0–1 |
| Bandwidth † | <$0.20 | <$0.30 | <$0.50 |
| GitHub (repo, Pages, Actions) | $0 | $0 | $0 |
| **Subtotal** | **≈ $7–10** | **≈ $10–15** | **≈ $17–27** |
| Music: Epidemic Sound Business (optional) | $30/month on the annual plan ($360/year), or $75 month-to-month | | |

**Not needed:** a dedicated IPv4 address (shared is fine), a database, a CDN, or a paid transcription service (Whisper runs on the server). A custom domain is optional (about £10/year).

**One-off setup:** $0 in fees. Anthropic is prepaid, so you'd buy a small amount of credit to start (for example $10–20). Fly.io bills monthly in arrears.

**Model choice:** Sonnet 5.5 ($2 / $10 per million tokens) would roughly halve the Claude cost, but with lower editing judgement. Given quality is the priority, the default stays **Opus 5.5**.

### Spending limits (four layers)

1. **Anthropic Console (hard stop):** prepaid credits with **auto-reload off**, and a workspace **monthly spend limit** (suggested $25).
2. **Server guard (checked before every AI call):**
   - `MONTHLY_BUDGET_USD=20` and `JOB_BUDGET_USD=2`;
   - `MAX_JOBS_PER_DAY=15` and `MAX_REVISIONS_PER_JOB=8`;
   - clip limits: 10 clips, 5 min and 3 GB each.
3. **Fly.io:** exactly one machine (never scales up), a fixed 20 GB volume, and it stops when idle. Also set a billing alert in the Fly dashboard if your plan offers one †.
4. **Music:** a flat subscription.

## Technical requirements

- **Accounts:**
  - Anthropic Console
  - Fly.io (card required)
  - optional: Epidemic Sound Business
  - two-factor authentication on all of them
- **GitHub secrets** (Settings → Secrets and variables → Actions): `FLY_API_TOKEN`, `ANTHROPIC_API_KEY`, `STUDIO_ACCESS_CODE` (32+ characters) and `STUDIO_SIGNING_SECRET`.
- **Deploy:** Actions → **Deploy AI Studio server (manual)** → Run. You can do it from a phone; no computer setup.
- **Connect:** open the studio and enter `https://<app>.fly.dev` and your access code. Then use Settings to upload the official AS logo (PNG), licensed tracks and any house-style rules.

## Privacy and security

See [`security-review.md`](security-review.md). In summary:
- marketing footage only, with a mandatory declaration and AI flags that block export;
- no filenames sent to the AI, and GPS metadata stripped from exports;
- originals deleted on export, everything after 7 days;
- access-code lockout after repeated wrong attempts, and short-lived signed links.

## Outstanding (in priority order)

| # | Item | Needs |
| --- | --- | --- |
| 1 | **Live Claude API test** before any ongoing spend: run the real planner on sample footage and review its decisions and actual cost | Your approval and an Anthropic API key with a small spend limit (about $0.50 total) |
| 2 | Real Whisper transcription test (the model download was blocked here) | Happens automatically at first deploy, or during item 1 if the network allows |
| 3 | Docker image build and first deploy | Your approval to create the Fly.io account and run the workflow |
| 4 | After deploy: set Fly volume snapshot retention to the minimum; confirm Anthropic data retention and accept the DPA | You (security review §6) |
| 5 | Official AS logo PNG and licensed music tracks | You |
| 6 | First real Reels from your footage, then tune grades and styles to your eye (adjust LUT strength, diffusion, pacing) | Your footage and feedback |
| 7 | Phase 2: automatic face blur for bystanders, beat-synced cuts, face-tracking crop for landscape footage, per-person logins (for Claire / staff), template library per content pillar | Prioritise after real-world use |
| 8 | Nurse Katie Injectables profile: brand assets, tone, clinic-specific compliance review | You |

## Running locally (development)

```sh
cd server
python -m venv .venv && . .venv/bin/activate && pip install -r requirements.txt pytest
python -m pytest -q tests          # no network or AI spend: heuristic planner + fixture transcripts
cp .env.example .env               # then: uvicorn app.main:app --port 8080
```
