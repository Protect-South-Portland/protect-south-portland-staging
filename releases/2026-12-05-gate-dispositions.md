# Gate dispositions, 2026-12-05

Reviewer output: `sweep3/verdict-notes.md` and `sweep3/review-chunks.json`
(100 captures, 93 pass, 7 fail, 140 review calls on `cove/vision:heavy`).
Those raw captures and outputs stay untracked under
`tests/evidence/uat-snapshots/2026-12-05/` by the changelog convention, so this
file is the disposition record that travels with the release.

Every failing capture is dispositioned below. A "fix" was rebuilt and
re-reviewed; an "accepted" finding is recorded here and does not block the
page.

## Fixed in `2ff326e` (round 1 findings)

- `index.html` all widths: the hero's Report an odor control shipped as
  `.btn--ghost`; teal ink on the dark card was near-invisible. Now
  `.btn--light`. Re-reviewed in sweep 3, pass.
- `act-now.html` 1024/1100/1440: four cards under a three-card first-child
  span left Watch the meetings beside a half-row hole. Span retired, grid is
  2x2. Re-reviewed, pass.
- `act-now.html` 768/1100/1440: three ask steps auto-placed with the report
  step alone in the left column and an empty dark half at right. The email
  step spans both rows; the two short steps stack beside it. Re-reviewed,
  pass.
- `404.html` 1024/1100/1440: white band under the footer because the page is
  shorter than the viewport. Body is a flex column, main grows, footer closes
  the bottom. Re-reviewed, pass.

## Fixed after sweep 3 (round 2 finding)

- `our-campaigns.html` 1440: the two photo cards' action links sat at
  different heights. The stylesheet carried `.card--photo p { flex: 1 }` to
  push the link down, but the paragraph sits inside `.card__body`, which was
  not a flex container, so the rule never applied. The body is a flex column
  now. `past-work.html` shares the card style and was re-reviewed with it.
  Round 3 capture of both pages: pass at all five widths.

## Accepted, not changed

- `act-now.html` 768: the reviewer read the `.card--glow` halo as an oversized
  focus ring on Tell your story. It is the 4px `--cyan-soft` card glow, the
  row-109 prominence treatment, and the card boxes themselves align. By
  design.
- `coastal-flooding.html` 1440: reported white chips behind footer words. The
  capture shows no chips; it is JPEG chroma noise around small text on the
  dark footer. No change.
- `pesticides.html` 1024: reported the footer credit flush to the viewport
  edge. The credit sits inside the footer base's 20px right padding like the
  rest of the footer. No change.
- `tank-farms.html` 412: the embedded map's own legend panel is taller than
  the 460px mobile iframe, so its last legend row and the Leaflet attribution
  clip at the card edge. The map subtree is committed from the private
  tank-farms checkout and is unchanged by this release; the clipping predates
  it and cannot be fixed from this repo without changing the embed's own
  layout. Recorded for the parent as a map-embed limitation.
- `videos.html` 412 and 1100: the Vimeo player shows a blocked-connection
  screen in the headless browser. Vimeo serves the same Cloudflare challenge
  on its own share page in this browser; the iframe renders as the intended
  16:9 box, the share page returns 200, and the embed URL is pinned by
  `tests/test_videos_page.py`. Playback is unverified in automation and is
  called out in the release PR for a real-browser check on staging.

## Capture repairs (not review rounds)

Two capture defects were repaired before the final sweep; neither was a site
defect and neither counts as a review round:

1. The first capture pass did not scroll, so every `loading="lazy"` image
   stayed collapsed and the review read figure captions without their
   figures (about, past-work, tank-farms). The capture walks the viewport now
   and waits for images.
2. After that fix, `scroll-behavior: smooth` was still animating when the
   screenshot fired, so the sticky masthead was captured mid-page on two
   pages. The capture disables smooth scrolling and waits for `scrollY === 0`.
