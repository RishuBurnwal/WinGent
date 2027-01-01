# WinGent Intro Animation + Resource Prompts

Use these prompts to generate a new, better `WinGent/ui/intro_animation.mp4` and all its visual resources. Prompts are in English because most image/video generators follow English best. Attach the current WinGent logo, bot lineup, and a reference frame where available to keep the brand consistent.

## 1) Splash video contract (must match existing app)

The app plays `WinGent/ui/intro_animation.mp4` full-screen in `#splashOverlay` (`object-fit: cover`) with no controls and no sound. `intro_animation.tsx` waits for the video to end, or hands off after a watchdog. Keep this contract:

- Resolution: `2280 x 1344` (the window's 1140x672 at 2x), 16:10-ish. Keep the main subject and text inside the central safe area so `cover` cropping on other window shapes does not cut text.
- Frame rate: 60 fps for smoothness. Avoid 24/30 fps.
- Duration: `6.67 s` (400 frames at 60 fps). Do not make it longer than 7 s.
- Codec after export: H.264 (`libx264`), `yuv420p`, pixel format 8-bit, faststart. No audio track.
- Background: clean white `#FFFFFF` at the start and end. The splash overlay is white; hard cuts to dark frames look bad.
- First frame: almost white (no sudden bright object on frame 0).
- Last frame: fade to pure white by ~6.55 s so the CSS overlay fade is invisible.
- No old brand text: never show "AutoCua" or "Automatic Computer use agent" cut off; the final brand word is exactly `WinGent` with capital W and G.
- Typography: clean geometric rounded sans, like Segoe UI / Inter / Manrope SemiBold. Grey `#9E9E9E` for the tagline, darker grey `#555555` or near-black for the `WinGent` wordmark, or keep both grey as in the current video.
- Characters: keep the existing WinGent robot team (white glossy helmet, dark red/pink visor, dark red knitted sweater, soft 3D toy-like studio render). No extra props, no weapons, no text on clothes except a tiny clean WinGent mark if it already exists.
- Camera: locked-off studio shot. No camera shake, no fast zoom, no spinning. The motion comes from the bots, the text, and light.

## 2) Complete prompt for the new `intro_animation.mp4`

### Option A — image-to-video generator (recommended)

Attach these reference images:
1. `logo.png` (WinGent mark)
2. `bot_lineup.png` (the WinGent robot team on white)
3. `splash_reference.png` (a clean frame at 5.6 s with the lineup and "WinGent")

Prompt:

> Create a 6.67 second, 60 fps, 2280x1344 brand intro video for "WinGent", a Windows computer-use AI agent, using the attached reference images for exact character and logo consistency. Pure white studio background with very soft warm-pink floor glow and gentle contact shadows. Stage 1 (0.10s–1.50s): the hero robot fades in at center, slightly larger, waking from a soft blur, blinking once with a friendly glowing dark-red/pink visor, glossy white helmet, dark red knitted sweater, soft toy-like 3D render, toy-scale proportions. Stage 2 (1.50s–3.30s): the hero shrinks and glides down to the bottom edge of the frame while the other three robots fan out from behind it into a neat lineup along the bottom, each doing a small cute idle motion or blink in sequence. Stage 3 (1.50s–4.30s): in the center, the tagline "Automatic Computer use agent" rises smoothly with a soft mask reveal, holds for a moment, then collapses upward into the single word "WinGent" in a clean rounded geometric semi-bold typeface, grey with a subtle soft shadow. Stage 4 (4.50s–5.50s): one soft white-to-silver shimmer sweeps left-to-right across "WinGent" while the robots blink in a left-to-right wave; a faint sparkle passes over the visor highlights. Stage 5 (5.75s–6.60s): the text and robots gently soften and fade out to pure white, ending on a clean white frame. Motion is smooth, calm, premium, playful, minimal; locked-off camera; no cuts, no zoom, no jump cuts, no extra text, no logos other than WinGent, no "AutoCua". Ensure the first frame is near-white and the last 0.15 s is pure white. Output silent video, 60 fps, H.264, yuv420p.

Negative prompt:

> text artifacts, misspelled text, extra words, "AutoCua", "Auto Cua", watermark, subtitles, UI elements, cursor, hands, photorealistic humans, busy background, dark background, flicker, jitter, morphing faces, changing character count, fast camera moves, lens flare chaos, motion blur smears, audio, low resolution, 24fps, cropped text, cramped edges.

### Option B — pure text-to-video generator (no reference attach)

Prompt:

> A premium 6.67-second, 60 fps, 2280x1344 studio brand intro on a pure white background for "WinGent", a Windows AI agent. A small team of cute glossy 3D toy robots with white helmets, dark red-pink glowing visors, and dark red knitted sweaters. 0.1–1.5s: one hero robot appears in the center from a soft blur, opens its eyes and blinks. 1.5–3.3s: the hero moves down and three more matching robots fan out behind it into a neat lineup at the bottom edge. 1.5–4.3s: the phrase "Automatic Computer use agent" rises in the middle in clean rounded grey typography, holds, then folds into the brand word "WinGent". 4.5–5.5s: a single silver shimmer glides across "WinGent" and the robots blink left to right. 5.75–6.6s: everything fades gently to pure white. Calm premium playful motion, locked camera, soft pink floor glow, clean minimal composition, exact spelling, no extra text, no watermark, no audio.

### Timing guide for editing / frame interpolation

Use this timeline if you generate in shorter clips and assemble/retime in an editor or with ffmpeg:

| Time | Event |
|---|---|
| 0.00–0.10 s | near-white blank hold |
| 0.10–1.50 s | hero robot fades in from blur, blinks |
| 1.50–3.30 s | hero shrinks/rises to bottom; team fades/fans into lineup |
| 1.50–2.05 s | "Automatic Computer use agent" title rises |
| 2.05–3.25 s | tagline holds |
| 3.25–3.55 s | tagline collapses/fades out |
| 3.55–4.30 s | "WinGent" wordmark rises in |
| 4.50–5.50 s | shimmer sweep + left-to-right bot blink wave |
| 5.75–6.55 s | fade to white |
| 5.60 s | reduced-motion still frame (good poster/thumbnail too) |

If the generator gives you 24/25/30 fps or a different aspect ratio, first crop/scale to `2280x1344` (cover, keep text centered), then use frame interpolation to 60 fps, then export H.264 `yuv420p` with no audio and `-movflags +faststart`. Replace only `WinGent/ui/intro_animation.mp4`; keep the filename and keep approximately the same duration so `intro_animation.tsx` timing still matches. Test with `venv/Scripts/python.exe wingent.py` (`WINGENT_UI=webview`) and screenshot the splash.

## 3) Resource prompts (generate every piece separately)

### Resource A — WinGent logo mark (transparent PNG / WebP)

Purpose: sidebar header and settings corner (`WinGent/ui/left_bar/logo.webp`), favicon/social avatar.

Prompt:

> Minimal geometric brand mark for "WinGent", a Windows computer-use AI agent. A compact interlocking knot / two linked rounded shapes forming a subtle "W" and a soft robot-eye or window pane at the center, clean vector-like edges, dark charcoal / near-black (#1F1F1F) with a small deep red / burgundy accent (#8E2F3C), flat design with one subtle gradient, centered on transparent background, generous padding, crisp at 32px and 1024px, no text, no letters besides the suggested W shape, no mockup, no shadow, no background, SVG-like precision, app icon quality.

Negative: photorealistic, 3D render noise, text, tagline, background scene, watermark, multiple logo variants in one image.

### Resource B — Master bot lineup on white (transparent PNG, 4096x2304 or larger)

Purpose: reference for the video, hero/empty-state art, about/social images.

Prompt:

> A neat lineup of four cute glossy 3D toy robots for the "WinGent" brand on a pure white background, studio product render, soft diffuse lighting, subtle contact shadows only. All robots share the same design language: oversized round white glossy helmet, smooth dark-red to pink glowing visor with two friendly eyes, soft rounded body, dark red knitted sweater with visible knit texture, small white gloved hands, toy-like proportions. Variations: hero robot at center-left slightly taller and confident, one smaller curious robot, one cheerful waving robot, one calm analytical robot with a tiny headset or visor detail. Clean composition with space above the lineup for the word "WinGent", high detail, consistent style, no text on image, no extra logos, no clutter, no dark background.

Negative: photorealistic humans, changing character design, extra robots, missing shadows, text, watermark, borders, uneven lighting, cropped feet/heads.

### Resource C — Hero robot character sheet (transparent PNG + 3/4 view)

Purpose: video first second, mascot illustrations, hero image.

Prompt:

> Character turnaround and hero pose of the WinGent robot mascot: glossy white rounded helmet, dark red-pink glowing visor with two friendly expressive eyes, soft toy-like body, dark red knitted sweater with fine knit texture and a tiny subtle WinGent knot badge on the chest, white gloved hands, rounded boots. Show front view, 3/4 view, side view, and a happy wave pose on a pure white background, consistent proportions, soft studio lighting, high-resolution product render, no text labels, no extra props, no watermark.

### Resource D — Individual team member portraits (4 separate transparent PNGs)

Generate one per robot so each can animate/blink separately.

Prompt template:

> Cute glossy 3D robot mascot, [ROLE: friendly hero / curious tiny robot / cheerful waving robot / calm analytical robot with tiny headset], white round helmet, dark-red-pink glowing visor, two expressive eyes, dark red knitted sweater, white gloves, soft toy-like proportions, centered front 3/4 view on transparent background, consistent WinGent brand style, studio soft light, crisp edges, high detail, no text, no watermark.

Use `[ROLE]` = `friendly hero`, `curious tiny robot`, `cheerful waving robot`, `calm analytical robot with a small headset`.

### Resource E — Studio background / floor plate (2280x1344, PNG)

Prompt:

> Empty clean white studio cyclorama background, pure white upper area, very soft warm blush-pink glow near the floor, subtle smooth floor gradient, ultra-minimal premium tech brand backdrop, no objects, no text, no pattern, no horizon line, 16:10 landscape, 2280x1344, high key lighting, designed for 3D characters composited in the foreground.

### Resource F — Soft glow / shimmer overlay (transparent PNG or short alpha video)

Prompt:

> Transparent overlay asset: a single elegant diagonal soft white and pale silver shimmer band, subtle sparkle particles, soft feathered edges, no background, no text, horizontal sweep ready, premium minimal motion-graphics element, high resolution, alpha PNG.

For a video version: "6.6 second transparent-alpha shimmer sweep, slow smooth left-to-right light band, tiny gentle sparkles, white/pale silver, no background, no text, loopable calm motion".

### Resource G — Typography lockup / end-card still (PNG, 2280x1344)

Prompt:

> Minimal end-card frame on pure white background, centered wordmark "WinGent" in clean rounded geometric semi-bold font, dark charcoal grey (#555555), slight soft shadow, tiny subtle WinGent knot logo optionally above the word, plenty of white space, 2280x1344, premium tech brand title card, no other text, exact spelling "WinGent", crisp vector typography.

Also make the tagline variant: same style, centered phrase `Automatic Computer use agent` in smaller grey type.

### Resource H — Poster / thumbnail frame (5.6 s still, 2280x1344)

Prompt:

> Final hero poster frame for WinGent intro: white studio background, four cute glossy toy robots with white helmets and dark red knitted sweaters standing in a neat lineup along the bottom, centered word "WinGent" above them in clean rounded grey typography, soft pink floor glow, minimal premium composition, exact spelling, 2280x1344, high detail, no extra text, no watermark, no dark background.

### Resource I — Reduced-motion still (PNG, 2280x1344)

Purpose: `prefers-reduced-motion` shows a still at 5.6 s (`STILL_AT = 5.6` in `intro_animation.tsx`). If you do not want to seek the video, you can also use this as a fallback poster.

Prompt:

> Same as poster frame but completely clean static composition, lineup of four WinGent robots under the centered word "WinGent", pure white background, balanced spacing, no motion blur, no text besides the single word "WinGent", 2280x1344.

### Resource J — Optional social / README banner (1600x900 or 2280x1344)

Prompt:

> Wide hero banner for WinGent computer-use agent: left side clean product scene with the WinGent robot team on white; right side simple abstract Windows-style glass window shapes and a subtle cursor trail suggesting automation; minimal white/pink glow palette, premium tech branding, plenty of copy space, no small unreadable text, no watermark.

## 4) Quick checklist before replacing assets

- Files kept in `WinGent/ui/` with existing names where the app loads them (`intro_animation.mp4`, `left_bar/logo.webp`).
- `intro_animation.mp4`: 2280x1344, 60 fps, about 6.67 s, H.264 yuv420p, no audio, first/last frame white, text G/V spelling and tagline exact.
- Run UI build (`cd WinGent/ui && npm run check`) only if TSX/CSS changed, not for replacing the video alone.
- Launch the real app and confirm the splash says `WinGent` and the handoff to the app still works.
