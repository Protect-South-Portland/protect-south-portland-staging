# Alignment fix test inventory

Change: staging page alignment audit and repair on December 22, 2026. Every modified rendering path is high priority for this change. No path touches Safety, Security, Financial, Privacy, Availability, or data Integrity, so the project-calibrated blast radius is low.

| Workflow path | Happy | Sad | Edge | Corner |
| --- | --- | --- | --- | --- |
| Render every public page through the shared header, content, and footer grid | Automated browser captures and existing `guard_visual` checks | Seeded invalid-layout fixture must fail the new alignment rule | 360px and 1280px join the standing 412, 768, 1024, 1100, and 1440px widths | Campaign hero, status, button row, divider, and briefing measured together at phone and desktop widths |
| Render the tank farms campaign head | Before-and-after screenshots plus geometric assertions | Misaligned campaign components must fail before the CSS change | 360px and 1280px included | Full and capped reading measures must retain their intentional left edge |
| Render shared cards, calls to action, event widgets, open-letter sheet, lists, and footer | Existing tests, baselines, and full-page screenshots | Existing seeded bad fixtures remain failing on their named checks | Narrowest and intermediate desktop widths | Interactive menus and campaign-specific containers stay usable without overflow |
| Build and validate the public tree | Declared pytest command, build, content scan, freshness, payload sweep, and deterministic guards | Existing negative fixtures and rejection tests | Rebuilt output must match committed `docs/` | No staging-only markup may enter the production tree |

Test levels: unit and integration coverage comes from the pure guard-rule tests; behavioral and automated UAT coverage comes from built-page assertions and browser geometry; smoke and end-to-end coverage comes from local full-site renders followed by served-staging URL checks; adversarial coverage comes from seeded misalignment and invalid-condition fixtures. The final report must include counts and any explicit skip with its reason.
