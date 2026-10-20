# Frontend spec

Summary of the frontend brief in `MASTER_PROMPT.md`. If they differ, the master prompt wins.

## Flow
1. Landing: one line on what it does, one on what it isn't, then consent.
2. Consent (before first upload): required 18+ and "screening aid, not a diagnosis"; required "photo analysed, not stored"; optional separate unticked "keep my photo to help improve the model". Under 18 is blocked.
3. Capture or upload: `<input type="file" accept="image/*" capture="environment">` plus desktop upload. Short guide, preview with use/retake. Downscale to 1280px longest side, JPEG 0.85.
4. Red flag question (swelling, fever, trouble swallowing or breathing, severe pain). "Yes" forces the urgent message (call 112 or nearest hospital).
5. Analysing: calm loading state.
6. Result: numbered report sections. Photo as a plate ("fig. 1, areas the tool focused on") with heatmap toggle and opacity slider. "Possible signs of ..." finding, model confidence bar, urgency badge (`routine`, `soon`, `urgent`; text plus icon plus color). Other possibilities collapsed. Care tips from `advice.json` (DRAFT until dentist review). Deletion code shown if the user contributed.
7. Clinic finder: shown always, prominent for `soon` and `urgent`; "nearest hospital" link for `urgent`. Location via browser geolocation (explain first) or typed city/pincode, or skip. Results show name, address, distance, open now, phone, website, directions, provider rating labeled as such. Copy: "results come from [provider], we don't recommend or vouch for any clinic".
8. Start over.

States to design: loading, success, inconclusive, poor quality, network error, server error, location denied, no clinics found.

## Pages
`/` flow, `/privacy`, `/about`, `/delete-my-data`, `/reviewer` (protected).

## Visual direction: enamel and ink
Editorial / gallery plate feel. No default tailwind look, no blue-grey medical look, no tooth clipart, no gradient blobs.
- Palette (verify WCAG AA for every pair, adjust if needed): bone `#F3EEE4`, enamel `#FBF9F4`, ink green `#10231E`, gum pink `#E9C4BA`, sage `#A9BFA4`, persimmon `#B93A0B` (sparingly).
- Type: Fraunces (headlines), Instrument Sans or DM Sans (body), IBM Plex Mono (numbers, labels). Self-hosted only.
- Layout: big type, whitespace, asymmetric editorial grid on desktop, mobile first at 360px, light theme first.
- Motion: small and purposeful (heatmap fade, confidence bar draw). Respect `prefers-reduced-motion`.

## Accessibility and i18n
WCAG AA, full keyboard use, labels on every control, alt text, usable at 200% zoom. `en.json` now, `hi.json` next, no hardcoded strings in components.

## Stack
Vite + React + TypeScript, tailwind as utility layer on our own tokens, react-i18next, tanstack query. Ask before swapping.

## Not allowed
Analytics, trackers, third party fonts or scripts, "diagnosis", "you have".
