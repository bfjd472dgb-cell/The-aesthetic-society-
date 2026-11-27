# katie ✦ video editor

A soft, aesthetic video editor that runs entirely in the browser. It's built for short vertical clips (Reels / TikTok), but feed, square and landscape formats work too. Your files never leave your device, and there's nothing to install or build.

## Run it

Open `index.html` in Chrome, Edge or Firefox. You can also serve the folder:

```sh
python3 -m http.server 8000   # then visit http://localhost:8000
```

Because it is a static site, it also works on GitHub Pages as is.

## What it does

- **Clips**: add videos and photos by picking them or dragging them in. Drag clips on the timeline to reorder them. You can trim start and end, split at the playhead, duplicate, and set volume per clip.
- **Photos**: choose how long each one shows, with an optional slow Ken Burns zoom.
- **Look**: 9 presets (Soft Film, Golden Hour, Vintage, Cool Dream, Pastel, Noir, Sage, Rosé, Original) plus sliders for brightness, contrast, saturation, warmth, fade, film grain and vignette.
- **Framing**: blur fill (blurred backdrop behind the video), crop to fill, or fit. There's also an optional soft fade between clips.
- **Text**: Editorial serif, Modern caps, Script and Typewriter styles, with colour swatches, a soft shadow or label background, and Fade / Rise / Typewriter animations. Drag text directly on the preview. On the timeline, drag a text bar to move it or drag its edges to change its timing.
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

## How it works

Everything is in plain HTML, CSS and JavaScript (`index.html`, `css/style.css`, `js/app.js`), with no dependencies.

- A single `<canvas>` composites the frame under the playhead. It draws the video or photo, applies the colour filter, then layers warmth (soft-light tint), fade (screen), vignette and animated grain (overlay), then the text.
- Playback time follows the active `<video>` element's clock, so picture and sound stay in sync. The next clip is pre-seeked just before each cut.
- Export plays the project through once in real time. A `MediaRecorder` captures `canvas.captureStream()` together with a Web Audio mix of the clip sound and the music. **Keep the tab visible while exporting**, because browsers pause background tabs.

## Limits

- Export runs in real time, so a 30 s edit takes about 30 s to export.
- Browsers without canvas filter support (some Safari versions) skip brightness, contrast and saturation; the app detects this and shows a note. Warmth, fade, grain and vignette still work.
- The project isn't saved between sessions. Reloading the page starts fresh.
