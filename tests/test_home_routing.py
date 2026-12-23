from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "docs"
SOURCE = (ROOT / "site" / "pages" / "index.html").read_text(encoding="utf-8")
CSS = (ROOT / "site" / "styles.css").read_text(encoding="utf-8")


def test_hero_start_control_follows_the_action_row_and_jumps_down():
    assert '<p class="cta-row hero__start">' in SOURCE
    start = SOURCE.index('<p class="cta-row hero__start">')
    action_row = SOURCE.index('<p class="hero__ask">')
    # The parent hero card closes before this control on the photo background.
    assert SOURCE.index('</div>', action_row) < start
    assert SOURCE.index('<p class="muted hero__note">', start) < SOURCE.index(
        '<h2 class="h3-look">Which one is you?</h2>', start)
    assert '<a class="btn btn--cta" href="#start-here">Find what you need\n</a>' in SOURCE
    assert 'A small group of <strong>volunteer neighbors</strong>, working with people across South Portland.' in SOURCE
    assert 'Our Work' not in SOURCE[start:SOURCE.index('<h2 class="h3-look">Which one is you?</h2>')]


def test_campaign_onward_sidebar_follows_the_evidence_at_every_width():
    marker = '<aside class="campaign__sidebar" aria-label="Where to go next">'
    assert marker in SOURCE
    assert '<h3>Want to help, or want to talk?</h3>' in SOURCE
    assert '<p class="campaign__onward-note">Ready to dig into the campaign?</p>' in SOURCE
    assert '<a class="btn btn--cta" href="tank-farms.html">Read the tank farms campaign</a>' in SOURCE
    assert "start-here" not in SOURCE[SOURCE.index(marker):]

    head = SOURCE.index('<section class="section" id="tank-farms">')
    end = SOURCE.index('</section>', head)
    body = SOURCE[head:end]
    facts = body.index('<div class="prose">')
    aside = body.index(marker)
    map_frame = body.index('<div class="map-frame">')
    photo = body.index('<figure class="figure">')
    assert photo < aside < facts < map_frame
    assert body.index('</aside>') < map_frame
    # There is no breakpoint that hides the outward route on phone screens.
    assert '.campaign__body { display: block; min-width: 0; }' in CSS
    aside_css = CSS[CSS.index('.campaign__sidebar {'):CSS.index('.hero__start {')]
    assert '@media' not in aside_css
    assert '.campaign__body {\n    display: grid;' in CSS
    assert 'grid-template-columns: minmax(0, 1fr) 280px;' in CSS
    assert '.campaign__sidebar { grid-column-start: 2; grid-row-start: 4; }' in CSS


def test_redirect_stub_does_not_ship_the_onward_sidebar():
    markup = (DOCS / "get-involved.html").read_text(encoding="utf-8")
    assert "campaign__sidebar" not in markup
    assert 'http-equiv="refresh"' in markup
