# Security and privacy review: Katie AI Studio

Scope: `studio.html` / `js/studio.js` (the iPhone front end), the processing server in `server/`, its planned Fly.io hosting, the Claude API, and the GitHub repository. Reviewed November 2026, before first deployment.

This is a technical review, not legal advice. GDPR and advertising obligations should be confirmed with a qualified adviser. The data-protection items below are listed so they can be checked.

## 1. What data flows where

| Data | Where it goes | Kept for |
| --- | --- | --- |
| Raw video clips | iPhone → your server (Fly.io, London), over HTTPS | Until export, then deleted. At most 7 days. |
| Audio / speech | Transcribed **on your server** (Whisper); never sent elsewhere | Transcript text kept with the job, up to 7 days |
| Sampled still frames (3–6 per clip, 512 px) + transcript text | Server → **Anthropic Claude API**, to plan the edit | Anthropic's API data retention (to confirm, see 5.2) |
| Drafts and exports | Server → iPhone, via private signed links | Up to 7 days, or until you tap **Delete** |
| Licensed music, logo, house-style notes | Server, permanently | Until you remove them |
| Access code | Your iPhone (local storage) and a server secret | Until changed |
| Footage, frames, transcripts | **Never** in GitHub or on the public website | |

## 2. Patient footage and sensitive information

**Position: patient-identifiable footage and clinical material are excluded from the system** until consent processes, a DPIA, secure storage, data processing agreements (DPAs) and retention policies are in place. Enforcement works in layers:

| Control | Status |
| --- | --- |
| Every new video requires the declaration "no patients, patient-identifiable information or clinical treatment" | ✅ Enforced by the server (refused without it) |
| The AI looks at every sampled frame and raises a **Blocked** flag for possible patients, members of the public, records, screens or treatment | ✅ Export refused until the clip is removed or a person writes a confirmation (stored with the job) |
| Rule checks on everything spoken and on screen: medicine names, "patient called…", date of birth, NHS number, medical history, results / before-and-after | ✅ "Needs review" flags |
| Clip filenames (which can contain names) are **not** sent to the AI | ✅ Fixed in this review |
| GPS location and device metadata stripped from every export | ✅ Fixed in this review (iPhone videos record where they were filmed) |
| Originals deleted as soon as you export; whole jobs after 7 days; **Delete from server now** button | ✅ |
| Faces of non-consenting people blurred automatically | ❌ Not built. Phase 2 candidate; until then, remove such clips. |

**Limits to be aware of:**
- The AI only sees 3–6 frames per clip, so a patient on screen for one second between samples could be missed. The declaration, and a person watching the draft, remain the primary safeguards.
- Sound isn't checked for background conversations beyond the transcript rules.

## 3. Findings

Severity: **High** means fix before go-live; **Medium** means fix before regular use; **Low** means improve later.

| # | Finding | Severity | Status |
| --- | --- | --- | --- |
| 1 | iPhone videos embed GPS location; exports could reveal the clinic or home address | High | **Fixed:** all metadata stripped (`-map_metadata -1`), checked by tests |
| 2 | Clip filenames were sent to the AI and could contain names | Medium | **Fixed** |
| 3 | A single shared access code could be guessed by brute force | Medium | **Fixed:** 10 wrong attempts locks that address out for 15 min; the code must be 32+ characters (the deploy refuses shorter) |
| 4 | Private video links carry a signature in the URL, which access logs would record | Medium | **Fixed:** access logging off; links expire after 2 h (was 6 h) |
| 5 | Upload size limits on music and logo files | Low | **Fixed:** 80 MB and 10 MB caps; the logo must be a real PNG |
| 6 | API responses could be cached, and browser security headers were missing | Low | **Fixed:** `no-store`, `nosniff`, `X-Frame-Options`, HSTS, no-referrer |
| 7 | **Fly.io volume snapshots.** Fly takes automatic daily volume snapshots, so "deleted" footage could survive in a snapshot for several days | **High** | **Open:** check after first deploy and set snapshot retention to the minimum, or turn snapshots off (step 6.3) |
| 8 | **Anthropic data retention.** Frames and transcripts sent to the API are held under Anthropic's commercial terms | Medium | **Open:** read the current API data-retention terms and sign the DPA (step 6.2) |
| 9 | Deleted files are removed from the file system but not securely overwritten | Low | Accepted: the volume is encrypted at rest (to confirm on Fly), and patient footage is excluded |
| 10 | The access code is stored in the iPhone browser's local storage | Low | Accepted: protect the phone with Face ID and a passcode; change the code if the phone is lost |
| 11 | Anything someone says on camera ends up in the AI prompt ("prompt injection") | Low | Mitigated: the AI can only return a validated edit plan, and every cut, text and flag passes through code checks. Worst case is an odd draft. |
| 12 | The repository is **public**: brand briefs, prompts and server code are readable by anyone | Low | Accepted for code. No secrets, footage or personal data are in the repo. Make it private if you'd rather not publish your prompts (GitHub Pages on a private repo needs a paid plan). |
| 13 | Single-user design: anyone with the code has full access | Low | Fine for one user. Add per-person logins before Claire or staff use it. |
| 14 | Secrets (API key, access code) are stored as GitHub and Fly secrets, never in code | ✅ | Deploy workflow checks they exist |
| 15 | Spending controls (monthly, per-video and daily limits, plus the Anthropic Console cap) | ✅ | Prevents bill shock if the code leaks |

## 4. Network and hosting

- HTTPS only (Fly forces it). CORS allows only the GitHub Pages site.
- The server runs in London (`lhr`). A single machine stops when idle, so there's nothing to attack while it's stopped.
- No database and no admin panel. There are only the API endpoints listed in `server/app/main.py`, all behind the access code, except `/healthz` and signed media links.
- Job IDs are random 64-bit values, and media links are HMAC-signed and time-limited.

## 5. UK GDPR checklist (to confirm with an adviser)

1. **ICO registration:** the academy is likely to need to pay the data protection fee as a controller.
2. **Processors:** Fly.io (hosting) and Anthropic (AI) both process personal data (faces and voices of staff and students). Get their DPAs and record international-transfer safeguards. Anthropic is US-based, so check the transfer mechanism.
3. **Consent and release forms** from everyone filmed (staff, students, models), covering AI-assisted editing and social media use.
4. **A DPIA before any patient or clinical footage is allowed.** Health data is special category data.
5. **A short privacy notice** covering filming, editing and retention for students and staff.
6. **Retention:** currently 7 days for footage and exports, and permanent for brand assets and house-style notes (which contain no personal data).

## 6. Steps before and just after go-live

1. Set a 32+ character `STUDIO_ACCESS_CODE` and keep it only on your phone and in GitHub secrets.
2. Confirm Anthropic's current API data-retention terms, and accept the DPA in the Console.
3. After the first deploy, check the Fly volume's snapshot settings in the dashboard and set the minimum retention, or turn snapshots off.
4. Turn on two-factor authentication for GitHub, Anthropic and Fly.io.
5. Run one test video with non-sensitive footage, and check the export has no location data (Photos → swipe up on the video: there should be no map).
