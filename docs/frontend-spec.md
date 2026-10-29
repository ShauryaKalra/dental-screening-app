# Frontend spec

Summary of the frontend brief in `MASTER_PROMPT.md`. If they differ, the master prompt wins.

## Flow
1. Landing: one line on what it does, one on what it isn't, then consent.
2. Consent (before first upload): required 18+ and "screening aid, not a diagnosis"; required "photo analysed, not stored"; optional separate unticked "keep my photo to help improve the model". Under 18 is blocked.
3. Capture or upload: phones open their own camera (`<input type="file" accept="image/*" capture="environment">`); computers open a live camera view (`getUserMedia`, needs HTTPS when deployed) with a capture button; gallery or file upload is always offered. The camera stops as soon as it is closed or a photo is taken. Short guide, preview with use/retake. Downscale to 1280px longest side, JPEG 0.85.
4. Red flag question (swelling, fever, trouble swallowing or breathing, severe pain). "Yes" forces the urgent message (call 112 or nearest hospital).
5. Analysing: the user's photo with a light sweeping over it.
6. Result: report sections. Photo as a plate ("fig. 1, areas the tool focused on") with heatmap toggle and opacity slider. "Possible signs of ..." finding, model confidence bar, urgency badge (`routine`, `soon`, `urgent`; text plus icon plus color). Other possibilities collapsed. Care tips from `advice.json` (DRAFT until dentist review). Deletion code shown if the user contributed.
7. Clinic finder: shown always, prominent for `soon` and `urgent`; "nearest hospital" link for `urgent`. Location via browser geolocation (explain first) or typed city/pincode, or skip. Results show name, address, distance, open now, phone, website, directions, provider rating labeled as such. Copy: "results come from [provider], we don't recommend or vouch for any clinic".
8. Start over.

States to design: loading, success, inconclusive, poor quality, network error, server error, location denied, no clinics found.

## Pages
`/` flow, `/privacy`, `/about`, `/delete-my-data`, `/reviewer` (protected).

## Visual direction: dark clinic (changed 2026-10-29)
The owner asked for a dark theme throughout and a reworked flow, so this replaces the earlier light "enamel and ink" direction. No default tailwind look, no tooth clipart, no gradient blobs.
- Palette (all tokens in `frontend/src/index.css`, contrast ratios recorded there): page `#0D1217`, panel `#151C23`, raised `#1D2730`, text `#E9EFF1`, muted `#9FB0BA`, accent ice-blue `#8BD5EE` (a dental curing lamp), status routine `#8FD3A8`, soon `#F0BF62`, urgent `#FF8A78`. Status colours always come with a word and an icon.
- Type: Fraunces (headlines), Instrument Sans (body), IBM Plex Mono (numbers). Self-hosted only. No all-caps labels, no numbered section headings.
- Layout: four-stop progress track (Agree, Photo, Question, Result), landing with a "How it works" panel, large choice cards for the red flag question, mobile first at 360px.
- Motion: a scan line over the user's own photo while it is analysed, the confidence bar draw, the heatmap fade. All respect `prefers-reduced-motion`.

## Accessibility and i18n
WCAG AA, full keyboard use, labels on every control, alt text, usable at 200% zoom. `en.json` now, `hi.json` next, no hardcoded strings in components.

## Stack
Vite + React + TypeScript, tailwind as utility layer on our own tokens, react-i18next, tanstack query. Ask before swapping.

## Not allowed
Analytics, trackers, third party fonts or scripts, "diagnosis", "you have".
