# katie ✦ video editor

The Aesthetic Society's video studio: a branded video editor that runs entirely in the browser. It's built for short vertical clips (Reels / TikTok), but feed, square and landscape formats work too. Your files never leave your device, and there's nothing to install or build.

## Use it

**Live site: https://bfjd472dgb-cell.github.io/The-aesthetic-society-/**

### On iPhone

1. Open the link in **Safari**.
2. Tap **Share**, then **Add to Home Screen**. Katie now opens full screen from her own icon.
3. Tap **Add videos or photos** to pick clips from Photos.
4. When an export finishes, tap **Save or share**, then **Save Video**, to put it in your camera roll.

Keep the screen on and Safari in front while exporting. iOS pauses pages in the background.

### Privacy

The site is just the app's code. Videos, photos and music you add are opened **on your device** and never uploaded anywhere, so nothing you edit can end up on the website. The repository also ignores media files (`.gitignore`), and the deploy workflow publishes only an explicit list of app files. It fails if a video, photo or audio file ever slips in.

### Run locally

Open `index.html` in Chrome, Edge, Firefox or Safari. You can also serve the folder:

```sh
python3 -m http.server 8000   # then visit http://localhost:8000
```

### Deployment

`.github/workflows/pages.yml` deploys to GitHub Pages on every push to the default branch (currently `claude/katie-video-editor-u5ez3j`, or `main` if you add one). It can also be run by hand from the Actions tab. In **Settings → Pages**, **Source** must be set to **GitHub Actions**.

## What it does

- **Clips**: add videos and photos by picking them or dragging them in. Drag clips on the timeline to reorder them. You can trim start and end, split at the playhead, duplicate, and set volume per clip.
- **Photos**: choose how long each one shows, with an optional slow Ken Burns zoom.
- **Look**: brand grades (Society Editorial, Clinical Clean, Founder Cinematic, Serious & Clear, Documentary, Champagne, Monochrome, Original), all warm and natural with soft contrast, plus sliders for brightness, contrast, saturation, warmth, fade, film grain and vignette.
- **Framing**: blur fill (blurred backdrop behind the video), crop to fill, or fit. There's also an optional soft fade between clips.
- **Text**: Heading (serif), Editorial (serif italic), Caption (sans) and Label (spaced caps) styles in the brand colours (ivory, champagne gold, beige, taupe, black). Backgrounds are a soft shadow or a label, and animations are Fade, Rise or Type-on. Drag text directly on the preview. On the timeline, drag a text bar to move it or drag its edges to change its timing.
- **Brand logo**: add the official AS logo file (Look → Brand logo). It is placed with locked proportions, never recoloured, and remembered on that device only.
- **Safe zones**: an optional guide showing where the Reels / TikTok interface covers the frame. It never appears in exports.
- **Music**: one background track. It loops if it's shorter than the edit and fades out over the final 1.5 s.
- **Export**: 1080-wide video at 30 fps with the mixed audio. You get MP4 (H.264) where the browser supports recording it (recent Chrome / Edge / Safari), otherwise WebM.

### Shortcuts

| Key | Action |
| --- | --- |
| Space | Play / pause |
| S | Split clip at playhead |
| T | Add text at playhead |
| Delete / Backspace | Delete selected text or clip |
| ← / → | Step one frame (hold Shift for 1 s) |
| Home / End | Jump to start / end |

## AI Studio (automated editing)

`studio.html` + `server/`: upload raw iPhone footage, describe the Reel in plain English ("Create a 30-second luxury educational Reel with subtitles and cinematic colour grading"), and get an AI-edited draft to preview, revise, approve and export, with or without licensed music. The AI chooses the moments, the order, the hook, the titles, the grade and the music. Code removes pauses and filler words, snaps the cuts, writes the captions and renders at 1080×1920.

Architecture, costs, spending limits, setup and privacy are in [`docs/ai-studio.md`](docs/ai-studio.md). Nothing paid runs until the server is deployed by hand.

## Brand brief

The Aesthetic Society's permanent video and brand instructions live in [`docs/brand-guidelines.md`](docs/brand-guidelines.md). That file includes a table mapping each content type to a preset and text styles.

## How it works

Everything is in plain HTML, CSS and JavaScript (`index.html`, `css/style.css`, `js/app.js`), with no dependencies.

- A single `<canvas>` composites the frame under the playhead. It draws the video or photo, applies the colour filter, then layers warmth (soft-light tint), fade (screen), vignette and animated grain (overlay), then the text.
- Playback time follows the active `<video>` element's clock, so picture and sound stay in sync. The next clip is pre-seeked just before each cut.
- Export plays the project through once in real time. A `MediaRecorder` captures `canvas.captureStream()` together with a Web Audio mix of the clip sound and the music. **Keep the tab visible while exporting**, because browsers pause background tabs.

## Limits

- Export runs in real time, so a 30 s edit takes about 30 s to export.
- On browsers without canvas filters (some Safari versions), brightness, contrast and saturation are approximated with blend modes. Colours can differ slightly from Chrome.
- Reordering clips by dragging works on desktop. On iPhone, use **← Move / Move →** in the Clip tab instead.
- The project isn't saved between sessions. Reloading the page starts fresh.
