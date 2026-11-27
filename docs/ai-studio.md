# Katie AI Studio: automated editing (Phase 1)

Upload raw iPhone footage, describe the Reel in plain English, and get a professionally edited draft you can preview, revise, approve and export.

- **Studio page:** `studio.html` on the GitHub Pages site (linked from the editor as **✦ AI Studio**).
- **Processing server:** `server/` (Python, FastAPI, FFmpeg, Whisper and the Claude API).

## How it works

```
iPhone (studio.html)                      Private server (London)
──────────────────────                    ─────────────────────────────────────────────
1. pick profile, type request,
   confirm "no patient footage"  ──────►  job created (spending + daily limits checked)
2. clips upload in 8 MB chunks   ──────►  probe: length, 4K, HDR, rotation, sound
   (resumes after signal drops)
                                          ANALYSE  speech → text with word timings (Whisper, on server)
                                                   fillers, retakes, pauses detected
                                                   3–6 frames per clip sampled (HDR tone-mapped)
                                          PLAN     Claude reads the transcript + frames + brand brief
                                                   → structured edit plan: best moments, order, hook,
                                                     titles, emphasis words, grade, music, flags
                                          EDIT     cuts snapped to word edges; "um"s and long pauses
                                                   removed; 9:16 reframe; brand grade; captions
3. watch draft, read the AI's    ◄──────  DRAFT    540×960 preview
   reasoning + compliance flags
4. "make it shorter…"            ──────►  REVISE   Claude edits its own plan → new draft (versions kept)
5. approve                       ──────►  EXPORT   1080×1920 H.264, −14 LUFS loudness;
                                                   music-free master + licensed-music mix
6. Save Video to Photos          ◄──────           originals deleted immediately; everything after 7 days
```

**The AI makes the creative decisions; code handles the precision.** Claude chooses which takes and moments to use, the order, the hook, the on-screen text, which words to emphasise, the grade and the music. Code snaps every cut to a word boundary, strips fillers and dead air, times the captions, and renders.

### Designed for Phases 2 and 3

| Later feature | Where it plugs in, with no rebuild |
| --- | --- |
| B-roll layering, picture-in-picture | New optional fields on `EditPlan` (`server/app/plan.py`) plus a layer in `render.py` |
| Face-tracking 9:16 crop | Another `framing` mode in `render.reframe_filter` |
| Beat-synced cuts | Beat times added to the analysis step, so the planner can see them |
| Templates per content pillar | More entries in the profile's `content_types` |
| Learning from approvals | Approved plans are already saved per version in `job.json` |
| Direct posting to Instagram / TikTok | A new worker action after `finalise` |
| Nurse Katie Injectables | Fill in `server/app/profiles/nurse_katie_injectables/` and set `"enabled": true`. It has its own brief, grades and compliance rules, and shares nothing with The Aesthetic Society profile. |

Each revision re-renders only the cuts that changed, because rendered pieces are cached.

## Proposed providers and costs

All prices are in US dollars, as these providers bill, and were checked in November 2026. Confirm them on each provider's page before you sign up.

| What | Recommended | Why | Cost |
| --- | --- | --- | --- |
| AI planner | **Anthropic Claude API**, Claude Opus 5.5 | Reads footage frames and transcripts and makes the creative editing decisions | $4 per million input tokens, $20 per million output tokens |
| Server | **Fly.io**, London (`lhr`), shared-cpu-4x, 4 GB | UK region, billed per second, **stops when idle** | About $27/month if it ran 24/7; you pay only while editing (about $0.04/hour) |
| Storage | Fly volume, 20 GB | Footage is kept only while a video is in progress | About $3/month *(volume price to confirm on fly.io)* |
| Transcription | **Whisper, on the server** | No per-minute fee, and audio never leaves your server | $0 |
| Music | **Epidemic Sound Business** (or any licence covering commercial social use) | Licensed for business and marketing use | $30/month billed annually, or $75 month-to-month |
| Website | GitHub Pages (already live) | | $0 |

### What one Reel costs

| Step | Typical (3–4 clips) | Worst case (10 clips × 2 min) |
| --- | --- | --- |
| First draft (AI plan) | about $0.10–0.20 | about $0.30 |
| Each revision (footage context reused from cache) | about $0.08–0.15 | about $0.20 |
| Server time (analyse, draft, final 4K export) | about $0.01–0.02 | about $0.05 |
| **Finished Reel with two revisions** | **about $0.30–0.50** | **about $0.75** |

### Monthly estimate

| | 10 Reels | 20 Reels | 40 Reels |
| --- | --- | --- | --- |
| Claude API | about $4 | about $8 | about $16 |
| Fly.io server and storage | about $3–4 | about $3–5 | about $4–6 |
| **Total excluding music** | **about $7–8** | **about $11–13** | **about $20–22** |
| With Epidemic Sound (annual plan) | +$30 | +$30 | +$30 |

**Initial setup costs:** $0 in fees. Anthropic is prepaid, so you'd buy a small amount of credit to start (for example $10–20). Fly.io bills monthly in arrears. The music subscription is optional; you can export without music and use in-app sounds instead.

Token use per Reel is an estimate until the first real runs. Each draft shows its actual AI cost, and Settings shows the month's total. Choosing Claude Sonnet 5.5 ($2 / $10 per million tokens) would roughly halve the AI cost. That's a quality trade-off for you to decide, so the default stays Opus 5.5.

## Spending limits: four layers

1. **Anthropic Console (hard stop).** Use prepaid credits with **auto-reload off**, and create a workspace with a **monthly spend limit** (suggested: $25). The API key lives in that workspace.
2. **The server's own guard (checked before every AI call):**
   - `MONTHLY_BUDGET_USD=20`: AI calls stop for the month once this is reached.
   - `JOB_BUDGET_USD=2`: maximum AI spend on any single video, including revisions.
   - `MAX_JOBS_PER_DAY=15` and `MAX_REVISIONS_PER_JOB=8`.
   - `MAX_CLIPS=10`, `MAX_CLIP_SECONDS=300` and `MAX_CLIP_MB=3000`.
   - Change any of these in `server/fly.toml` and redeploy.
3. **Fly.io:** one machine of a fixed size (no autoscaling), a fixed 20 GB volume, and it stops when idle. Also set a billing alert or limit in the Fly dashboard if your plan offers one. I couldn't confirm Fly's current options from here.
4. **Music:** a flat subscription with no per-track fees.

## Technical requirements

- **Accounts:**
  - Anthropic Console (API key)
  - Fly.io (card required)
  - Optional: Epidemic Sound Business
- **GitHub repository secrets** (Settings → Secrets and variables → Actions):
  - `FLY_API_TOKEN`
  - `ANTHROPIC_API_KEY`
  - `STUDIO_ACCESS_CODE` (32+ random characters)
  - `STUDIO_SIGNING_SECRET`
- **Deploying:** Actions → **Deploy AI Studio server (manual)** → Run. It creates the app and volume in London and deploys. You can do it all from a browser, with no computer setup.
- **Connecting:** open the studio and enter `https://<app-name>.fly.dev` and your access code. Then use **Settings** to upload the official AS logo (PNG) and your licensed music tracks.

## Privacy and compliance

- **Marketing footage only.** Every upload requires the declaration that there are no patients, patient-identifiable information or clinical treatment. The AI also flags any frame that might show a patient with **Blocked**, and export is refused until a person removes the clip or records a written confirmation (kept with the job).
- **Where footage goes:**
  - Footage stays on your server in London, and speech is transcribed there.
  - Still frames and the transcript text are sent to the Claude API to plan the edit. Anthropic is a data processor under its commercial terms; review its data processing addendum as part of your GDPR work.
- **Deletion:** original clips are deleted as soon as you export, and whole jobs after 7 days (`RETENTION_DAYS`). **Delete from server now** removes a job straight away.
- **Rule checks on top of the AI's own checks:**
  - prescription-only medicine names
  - guarantees
  - earnings claims
  - accreditation and qualification wording
  - prescribing
  - before-and-after or results references
  - eligibility claims

  Flags marked "Needs review" still need a person, ideally a clinical or advertising reviewer, before posting.
- **Patient and clinical footage stays excluded** until consent processes, GDPR assessment, secure storage, data processing agreements and retention policies are in place.

## Running locally (for development)

```sh
cd server
python -m venv .venv && . .venv/bin/activate && pip install -r requirements.txt pytest
python -m pytest -q tests          # no network or AI spend: heuristic planner + fixture transcripts
cp .env.example .env               # then: uvicorn app.main:app --port 8080
```
