#!/usr/bin/env python3
"""Build the fork's staging serve tree onto the staging-pages branch.

Under the fork model (migration plan 2026-11-24) staging is a fork whose
Pages must NOT serve main directly. A branch deployment reads the served
directory's CNAME file as its custom domain, and fork main is shared
verbatim with upstream through release pull requests, so the staging
hostname can never live in main. This tool writes the generated serve
branch instead:

- refuses unless the committed docs/ tree is a fresh build (release_check),
  because staging must preview exactly the bytes a release PR would carry;
- copies docs/ (minus any CNAME) and runs the psp_public scan over the
  copy, the same pre-injection order publish.py used;
- writes the staging robots.txt (Disallow-all) and a per-page noindex
  meta: the crawl protection that is ledger row 42's honest core. The
  cookie gate and the row-79 stamp are NOT carried — the operator ruling
  on their disposition is pending on the migration decision card, and
  this file is the place that ruling amends. The branch's own commit
  names what it serves, which is the stamp's question answered
  structurally;
- renders review.html from the committed staging/review.yaml just before the
  gate is applied, so every round has one page the operator can look at and
  one reply. The page exists only in this serve tree: docs/ never carries it,
  no page links it, and production cannot ship it;
- writes the CNAME naming the staging host, the one file that makes this
  branch differ from main and the reason it exists;
- commits the tree onto staging-pages and pushes, appending — never a
  force push, so the branch's history is a readable serve log. The push
  sweeps the checkout clean before staging (ledger row 136, 2026-11-25:
  `git rm` removes tracked files only, so untracked bytecode the serve
  process itself created survived to be swept into the serve commit by
  `git add -A`), and the copy into the serve tree excludes caches and OS
  droppings at the prepare boundary;
- after a successful push, stamps the served state with an annotated
  `staging-<serve sha>` review tag on the fork-main commit the serve
  was generated from (ledger row 103, operator instruction:
  "Staging should get a tag for editorial review checkouts, but
  merges/changes should always deploy to it"). The tag is bookkeeping
  for editorial review checkouts, never a deploy trigger: a missing
  tag never holds a staging update back, a sha whose tag exists is a
  no-op, and a failed tag push reports without failing the serve.

Usage:
  python3 tools/staging_serve.py            # prepare + verify, no push
  python3 tools/staging_serve.py --push     # the fork's CI path
"""
import argparse
import datetime
import html
import os
import re
import shutil
import json
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import publish
import psp_public
import release_check

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

STAGING_HOST = "staging.protectsouthportland.org"  # ledger row 41
SERVE_BRANCH = "staging-pages"

# the serve tree's robots variant and noindex injection come from
# publish.apply_staging_gate (row 42 as amended by row 60; ledger row 128)


def require_fresh(diffs):
    """Refuse to serve a committed tree that is not a fresh build.

    Staging previews the bytes a release PR would carry. If it silently
    rebuilt from source instead, it could serve content that fails the
    release gate, so a stale committed tree stops the serve loud.
    """
    if diffs:
        raise SystemExit(
            "staging serve: the committed docs/ tree is not a fresh "
            "build, refusing to serve it:\n  " + "\n  ".join(diffs))


GATE_MARKER = publish.GATE_MARKER
GATE_ROBOTS_TEXT = publish.GATE_ROBOTS_TEXT

# The round review's source of truth. Committed, hand-edited each round, and
# read at serve time with no network. The page it becomes lives only in the
# serve tree; docs/ never carries it.
REVIEW_SOURCE = os.path.join(ROOT, "staging", "review.yaml")
REVIEW_STATUSES = ("fixed", "new", "not in this round")


def _review_text(value, where):
    """One scalar from the review source, unquoted when quoted."""
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
        value = value[1:-1]
    if not value:
        raise SystemExit(f"{where}: empty value in the review source")
    return value


def load_review_source(path):
    """Read staging/review.yaml into plain data, loud on any shape it lacks.

    The committed file is deliberately a small YAML subset: one `round`
    line, a `sections` list of title/href/entries, and `deferred` and
    `how_to_reply` lists. The build pipeline is stdlib-only, so this parser
    covers that subset instead of importing a YAML library. Every
    unexpected line, missing field, or unknown status is a SystemExit that
    names the file and line.
    """
    data = {"round": None, "sections": [], "deferred": [], "how_to_reply": []}
    block = None
    section = None
    entry = None
    with open(path, encoding="utf-8") as handle:
        for line_no, raw in enumerate(handle, 1):
            line = raw.rstrip("\n")
            stripped = line.strip()
            where = f"{path}:{line_no}"
            if not stripped or stripped.startswith("#"):
                continue
            indent = len(line) - len(line.lstrip(" "))
            if indent == 0:
                key, sep, rest = stripped.partition(":")
                if not sep:
                    raise SystemExit(f"{where}: expected 'key: value', got {stripped!r}")
                if key == "round":
                    data["round"] = _review_text(rest, where)
                    block = None
                elif key in ("sections", "deferred", "how_to_reply"):
                    if rest.strip():
                        raise SystemExit(
                            f"{where}: {key} must open a block, not hold a value")
                    block = key
                    section = None
                    entry = None
                else:
                    raise SystemExit(f"{where}: unknown top-level key {key!r}")
                continue
            if block is None:
                raise SystemExit(f"{where}: indented line outside a block")
            if block == "sections":
                if indent == 2 and stripped.startswith("- "):
                    section = {"title": None, "href": None, "entries": []}
                    data["sections"].append(section)
                    entry = None
                    key, sep, rest = stripped[2:].partition(":")
                    if not sep or key != "title":
                        raise SystemExit(f"{where}: a section starts with '- title:'")
                    section["title"] = _review_text(rest, where)
                elif indent == 4 and section is not None:
                    key, sep, rest = stripped.partition(":")
                    if not sep:
                        raise SystemExit(f"{where}: expected 'key: value', got {stripped!r}")
                    if key == "href":
                        section["href"] = _review_text(rest, where)
                    elif key == "entries":
                        if rest.strip():
                            raise SystemExit(
                                f"{where}: entries must open a block, not hold a value")
                    else:
                        raise SystemExit(f"{where}: unknown section key {key!r}")
                elif indent == 6 and stripped.startswith("- ") and section is not None:
                    entry = {"status": None, "text": None}
                    section["entries"].append(entry)
                    key, sep, rest = stripped[2:].partition(":")
                    if not sep or key != "status":
                        raise SystemExit(f"{where}: an entry starts with '- status:'")
                    entry["status"] = _review_text(rest, where)
                elif indent == 8 and entry is not None:
                    key, sep, rest = stripped.partition(":")
                    if not sep:
                        raise SystemExit(f"{where}: expected 'key: value', got {stripped!r}")
                    if key == "text":
                        entry["text"] = _review_text(rest, where)
                    elif key == "issue":
                        try:
                            entry["issue"] = int(rest.strip())
                        except ValueError:
                            raise SystemExit(
                                f"{where}: issue must be a feedback issue number") from None
                    else:
                        raise SystemExit(f"{where}: unknown entry key {key!r}")
                else:
                    raise SystemExit(f"{where}: unexpected line or indentation in sections")
            elif indent == 2 and stripped.startswith("- "):
                data[block].append(_review_text(stripped[2:], where))
            else:
                raise SystemExit(
                    f"{where}: {block} takes '- ' lines at two spaces")
    if not data["round"]:
        raise SystemExit(f"{path}: no round line")
    if not data["sections"]:
        raise SystemExit(f"{path}: no sections")
    for section in data["sections"]:
        if not section["title"] or not section["href"]:
            raise SystemExit(f"{path}: a section is missing its title or href")
        if not section["entries"]:
            raise SystemExit(f"{path}: section {section['title']!r} has no entries")
        for entry in section["entries"]:
            if entry["status"] not in REVIEW_STATUSES:
                raise SystemExit(
                    f"{path}: section {section['title']!r} has status "
                    f"{entry['status']!r}; use one of {REVIEW_STATUSES}")
            if not entry["text"]:
                raise SystemExit(
                    f"{path}: section {section['title']!r} has an entry with no text")
    for key in ("deferred", "how_to_reply"):
        if not data[key]:
            raise SystemExit(f"{path}: no {key} entries")
    return data


REVIEW_STYLE = """
:root{color-scheme:light}
body{margin:0;background:#f4f7f7;color:#1d3e40;font:16px/1.55 'Segoe UI',system-ui,sans-serif}
main{max-width:46rem;margin:0 auto;padding:2.4rem 1.2rem 4rem}
h1{margin:0 0 .4rem;font-size:1.7rem}
h2{margin:1.9rem 0 .6rem;font-size:1.15rem}
a{color:#255e7c}
.round{margin:0 0 1rem;font-size:1.05rem}
.meta{margin:0 0 1.4rem;color:#5c6b6d;font-size:.9rem}
code{font:.85em ui-monospace,SFMono-Regular,Menlo,monospace;word-break:break-all}
ul{margin:.3rem 0 0;padding-left:1.2rem}
li{margin:.35rem 0}
.status{display:inline-block;min-width:6.3rem;margin-right:.45rem;padding:.05rem .45rem;border-radius:999px;font-size:.78rem;font-weight:700;text-align:center;text-transform:none}
.status--fixed{background:#d8ece2;color:#1d5c3c}
.status--new{background:#dbe8f4;color:#1d4a6b}
.status--not-in-this-round{background:#eee9dc;color:#5b4d2a}
.deferred,.reply{margin-top:2.2rem;padding-top:.4rem;border-top:1px solid #d5e0e0}
""".strip()


def _review_href(href):
    return f"https://{STAGING_HOST}/{href}"


def render_review_page(dst, review_source=None):
    """Render staging/review.yaml into review.html inside the serve tree.

    Reads the staging manifest for the served head sha and the render time,
    writes one standalone page (no site nav, no sitemap entry), and fails
    loud when the source or manifest cannot supply what the page claims.
    The staging gate is applied by the caller afterward, so this page
    carries the same passphrase gate and noindex as every served page.
    """
    review_source = review_source or REVIEW_SOURCE
    data = load_review_source(review_source)
    manifest_path = os.path.join(dst, "staging-manifest.json")
    if not os.path.exists(manifest_path):
        raise SystemExit(
            f"{manifest_path}: the serve manifest must exist before the "
            "review page is rendered")
    with open(manifest_path, encoding="utf-8") as handle:
        manifest = json.load(handle)
    head = manifest.get("head")
    served = manifest.get("served")
    if not head:
        raise SystemExit(
            f"{manifest_path}: no head sha, so the review page cannot say "
            "which staging tree it describes")
    if not served:
        raise SystemExit(f"{manifest_path}: no served time for the review page")
    lines = [
        "<!DOCTYPE html>",
        '<html lang="en">',
        "<head>",
        '<meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width, initial-scale=1">',
        "<title>Staging round review &mdash; Protect South Portland</title>",
        '<meta name="description" content="The staging round review of site changes, rewritten every round.">',
        "<style>",
        REVIEW_STYLE,
        "</style>",
        "</head>",
        "<body>",
        '<main class="review">',
        "<h1>Staging round review</h1>",
        f'<p class="round">{html.escape(data["round"])}</p>',
        f'<p class="meta">Served head <code>{html.escape(head)}</code>. '
        f'Rendered <time datetime="{html.escape(served)}">{html.escape(served)}</time>.</p>',
    ]
    for section in data["sections"]:
        lines.append("<section>")
        lines.append(
            f'<h2><a href="{html.escape(_review_href(section["href"]))}">'
            f'{html.escape(section["title"])}</a></h2>')
        lines.append("<ul>")
        for entry in section["entries"]:
            css = entry["status"].replace(" ", "-")
            lines.append(
                f'<li><span class="status status--{css}">'
                f'{html.escape(entry["status"])}</span>'
                f'{html.escape(entry["text"])}</li>')
        lines.append("</ul>")
        lines.append("</section>")
    lines.append('<section class="deferred">')
    lines.append("<h2>Not in this round</h2>")
    lines.append("<ul>")
    for item in data["deferred"]:
        lines.append(f"<li>{html.escape(item)}</li>")
    lines.append("</ul>")
    lines.append("</section>")
    lines.append('<section class="reply">')
    lines.append("<h2>How to reply</h2>")
    lines.append("<ul>")
    for item in data["how_to_reply"]:
        lines.append(f"<li>{html.escape(item)}</li>")
    lines.append("</ul>")
    lines.append("</section>")
    lines += ["</main>", "</body>", "</html>"]
    path = os.path.join(dst, "review.html")
    open(path, "w", encoding="utf-8").write("\n".join(lines) + "\n")
    return path


def prepare_serve_tree(src_docs, dst, cname, base_sha=None, passphrase=None,
                       review_source=None):
    """... (gate note) ..."""
    """Build the serve tree in dst from the committed docs/ tree.

    Copy (minus any CNAME file), scan the copy before injecting anything
    (the same order the publish staging leg used), then write the staging
    crawl protection, the noindex meta on every page, .nojekyll, and the
    CNAME that names the staging host. Writes staging-manifest.json (the
    staging preview bar's served time and the fork sha the tree was built
    from; ledger row 127). Then the row-42 cookie gate rides this same tree:
    the passphrase resolves from the environment (workspace .env fallback),
    a serve run refuses loud without one, and publish.apply_staging_gate
    injects the noindex meta and the gate into every served page (row 128;
    ledger row 42 as amended by row 60). Before the gate runs, the round
    review page is rendered from review_source (staging/review.yaml by
    default) and scanned, so review.html is the last page the gate covers.
    Returns the gated page count.
    """
    os.makedirs(dst, exist_ok=True)
    # Bytecode junk never rides the serve tree (ledger row 136, 2026-11-25):
    # caches and OS droppings are excluded at the copy boundary even if a
    # committed docs/ tree ever grows them.
    ignore_junk = shutil.ignore_patterns("__pycache__", "*.pyc", "*.pyo",
                                         ".DS_Store")
    for entry in sorted(os.listdir(src_docs)):
        if entry == "CNAME" or entry == "__pycache__" or entry == ".DS_Store" \
                or entry.endswith((".pyc", ".pyo")):
            continue
        src = os.path.join(src_docs, entry)
        if os.path.isdir(src):
            shutil.copytree(src, os.path.join(dst, entry), dirs_exist_ok=True,
                            ignore=ignore_junk)
        else:
            shutil.copy2(src, os.path.join(dst, entry))
    open(os.path.join(dst, ".nojekyll"), "w").write("")
    manifest = {"served": datetime.datetime.now(
        datetime.timezone.utc).isoformat(timespec="seconds")}
    if base_sha:
        manifest["head"] = base_sha
    open(os.path.join(dst, "staging-manifest.json"), "w",
         encoding="utf-8").write(json.dumps(manifest) + "\n")
    psp_public.assert_clean(
        psp_public.scan_tree(dst), "staging serve tree (pre-injection)")
    open(os.path.join(dst, "CNAME"), "w", encoding="utf-8").write(cname + "\n")
    # The round review page rides the serve tree and nothing else. It is
    # rendered after the tree scan (so it cannot be forgotten) and scanned
    # by name, then the gate below covers it like every other page.
    review_page = render_review_page(dst, review_source)
    psp_public.assert_clean(
        psp_public.scan_file(review_page, "review.html"),
        "staging review page")
    if passphrase is None:
        passphrase = publish.staging_passphrase()
    gated = publish.apply_staging_gate(dst, passphrase)
    return gated


def _git(*cmd, cwd):
    proc = subprocess.run(["git", *cmd], cwd=cwd, capture_output=True,
                          text=True)
    out = proc.stdout.strip()
    if proc.returncode != 0:
        err = proc.stderr.strip()
        if err:
            out = f"{out}\n{err}" if out else err
    return proc.returncode == 0, out


def branch_exists(branch, cwd, remote="origin"):
    """True when the serve branch exists on `remote` or locally.

    The remote check comes first (the fork's CI world); a repo with no
    remote (tests) falls back to the local ref.
    """
    ok, _ = _git("fetch", remote, branch, cwd=cwd)
    if ok:
        return True
    ok, _ = _git("show-ref", "--verify", f"refs/heads/{branch}", cwd=cwd)
    return ok


# Row 141 (2026-11-25, the lane's note): --push used to hardcode `origin`,
# so a hand-run serve scattered a staging-pages branch onto whatever origin
# named — the site repo's own origin carries tonight's stray branch
# (9ee6914) as the evidence. The serve remote is now resolved explicitly
# and judged by host: a GitHub push URL must name the fork exactly, or the
# serve refuses loud. Local paths (the test world, approved bare fixtures)
# are allowed: they are not public scatter targets.
FORK_REPO = "Protect-South-Portland/protect-south-portland-staging"

# Issue #140 (2026-11-25, the widening row 142 carried): the first fence
# matched the two canonical spellings only, `https://github.com/...` and
# `git@github.com:...`, so six valid-but-noncanonical forms naming upstream
# passed it: the ssh scheme, ssh.github.com on its port, an embedded
# credential, an http scheme, and a case-variant host. The judge below reads
# the host and the repo path instead of the spelling, so scheme, port, host
# case and credentials cannot disguise which repo a URL names. Still
# deterrence, not a security boundary, in row 42's tradition: a remote that
# git can resolve some other way is outside what a URL-shaped fence can see.
_GITHUB_HOSTS = frozenset({"github.com", "ssh.github.com", "www.github.com"})
_URL_SCHEME = re.compile(r"^(?P<scheme>[A-Za-z][A-Za-z0-9+.-]*)://(?P<rest>.*)$")
# The scp-like form git still accepts: an optional user, a host (optionally
# with a port), a colon, then the path. A local path has no colon before its
# first slash, so `/tmp/x.git`, `../origin.git` and `C:\src\x.git` never match.
_SCP_LIKE = re.compile(
    r"^(?:[^@/]+@)?(?P<host>[A-Za-z0-9](?:[A-Za-z0-9.-]*[A-Za-z0-9])?)"
    r"(?::[0-9]+)?:(?P<path>.*)$")


def _github_repo(url):
    """The `owner/repo` a GitHub-shaped push URL names, else None.

    Returns "" for a GitHub host with no repo path, which names no fork and
    is therefore refused rather than waved through.
    """
    url = url.strip()
    scheme = _URL_SCHEME.match(url)
    if scheme:
        authority, _, tail = scheme.group("rest").partition("/")
        if "@" in authority:  # credentials are not part of the host
            authority = authority.rsplit("@", 1)[1]
        host = authority.split(":", 1)[0]
        path = "/" + tail
    else:
        scp = _SCP_LIKE.match(url)
        if not scp:
            return None
        host, path = scp.group("host"), scp.group("path")
    if host.lower() not in _GITHUB_HOSTS:
        return None
    repo = path.strip("/")
    if repo.lower().endswith(".git"):
        repo = repo[:-4]
    return repo


def serve_remote_ok(url):
    """True when a push URL may receive a serve push.

    A URL whose host is GitHub, in any working spelling, must name FORK_REPO;
    any other GitHub repo, upstream included, is refused, and so is a GitHub
    host that names no repo at all. A URL whose host is not GitHub (a local
    path, a bare fixture, another forge) is allowed: it is not the scatter
    target this fence is built for.
    """
    repo = _github_repo(url)
    if repo is None:
        return True
    # GitHub compares owner and repo case-insensitively, so the fork's
    # spelling in a different case still names the fork.
    return repo.lower() == FORK_REPO.lower()


# The machine identity the serve commit carries when the environment
# has none. A bare Actions runner ships no user.name/user.email (the
# fork's first serve run, 45431398640, died at the commit step for
# exactly this reason), so a generated serve branch must be committable
# with zero pre-configuration. A configured identity always wins.
SERVE_COMMITTER_NAME = "psp staging serve"
SERVE_COMMITTER_EMAIL = "staging-serve@users.noreply.github.com"
SERVE_COMMITTER = f"{SERVE_COMMITTER_NAME} <{SERVE_COMMITTER_EMAIL}>"


def _commit_identity(cwd):
    """`-c` identity flags for the serve commit when none is configured."""
    ok, _ = _git("config", "user.email", cwd=cwd)
    if ok:
        return []
    return ["-c", f"user.name={SERVE_COMMITTER_NAME}",
            "-c", f"user.email={SERVE_COMMITTER_EMAIL}"]


def push_serve_branch(tree_dir, branch, cwd, base_sha, cname=STAGING_HOST,
                      remote="origin"):
    """Commit the prepared tree onto the serve branch and push.

    Append-only: an existing branch is checked out, cleared and rebuilt
    with a new commit on top, and the push is a plain fast-forward. The
    branch history is the serve log; nothing is ever force-pushed. The
    push goes to `remote` (row 141): its push URL is resolved first and
    judged by host — a GitHub repo URL must name the fork, or the serve
    refuses loud before anything moves.

    After a successful branch push the served state is stamped with the
    `staging-<serve sha>` review tag (ledger row 103, operator
    instruction 2026-11-24). The tag is bookkeeping, never a gate: a
    failed tag push reports but does not fail the serve, because the
    serve landed.
    """
    ok, url = _git("remote", "get-url", "--push", remote, cwd=cwd)
    if not ok:
        raise SystemExit(
            f"cannot resolve the serve remote {remote!r} ({url}); the serve "
            "pushes only to an explicitly resolvable remote")
    if not serve_remote_ok(url):
        raise SystemExit(
            f"the serve remote {remote!r} pushes to {url}, which does not "
            f"name {FORK_REPO} — refusing to scatter a staging serve; pass "
            "--remote with the fork's remote (e.g. --remote staging-fork)")
    if branch_exists(branch, cwd, remote=remote):
        ok, _ = _git("checkout", "-B", branch, f"{remote}/{branch}", cwd=cwd)
        if not ok:  # local-only branch (test world): no remote ref to -B onto
            ok, _ = _git("checkout", branch, cwd=cwd)
        if not ok:
            raise SystemExit(f"cannot check out the serve branch {branch}")
    else:
        ok, _ = _git("checkout", "--orphan", branch, cwd=cwd)
        if not ok:
            raise SystemExit(f"cannot create the orphan serve branch {branch}")
    _git("rm", "-rf", "--ignore-unmatch", ".", cwd=cwd)
    # `git rm` removes TRACKED files only. Untracked bytecode the serve
    # process itself created — tools/__pycache__ from the imports at startup
    # (cpython-314 on the Actions runner, row 136), or tests/__pycache__ and
    # tools/__pycache__ left by pytest in a local checkout — survives the rm,
    # and the `git add -A` below would sweep it into the serve commit (the
    # junk that reached staging-pages tonight). Sweep the checkout clean
    # before staging; only the prepared tree may enter the commit.
    ok, why = _git("clean", "-fdx", cwd=cwd)
    if not ok:
        raise SystemExit(
            f"cannot clear untracked files from the serve checkout: {why}")
    shutil.copytree(tree_dir, cwd, dirs_exist_ok=True)
    ok, _ = _git("add", "-A", cwd=cwd)
    if not ok:
        raise SystemExit("cannot stage the serve tree")
    when = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    ok, why = _git(
        *_commit_identity(cwd), "commit", "-m",
        f"Serve {base_sha[:12]} — {when}\n\n"
        f"Generated by tools/staging_serve.py from {base_sha}; "
        "staging-pages is a serve branch, do not edit by hand.",
        cwd=cwd)
    if not ok:
        raise SystemExit(f"cannot commit the serve tree: {why}")
    ok, sha = _git("rev-parse", "HEAD", cwd=cwd)
    if not ok:
        raise SystemExit("cannot read the serve commit")
    ok, why = _git("push", remote, branch, cwd=cwd)
    if not ok:
        raise SystemExit(f"cannot push the serve branch {branch}: {why}")
    print("staging serve: " + tag_served_state(cwd, base_sha, cname=cname,
                                              remote=remote))
    return sha


# Ledger row 103 (operator instruction, 2026-11-24, verbatim: "Staging
# should get a tag for editorial review checkouts, but merges/changes
# should always deploy to it"). The tag names the same short sha the
# serve branch's subject names, so tag and branch agree on what was
# served; it points at the fork-main commit the serve was generated
# from, because that commit — source plus the built docs/ — is the
# reviewable tree an editorial reviewer wants to check out. Tags append
# for the life of the repo: a sha whose tag exists is a no-op, and a
# failed tag push never fails the serve run, whose outcome is the
# branch's, not the tag's.

TAG_PREFIX = "staging-"


def review_tag_name(base_sha):
    return f"{TAG_PREFIX}{base_sha[:12]}"


def _review_annotation(base_sha, cname, run_id):
    when = datetime.datetime.now(
        datetime.timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    return (
        f"staging served {base_sha[:12]} on {cname}\n\n"
        f"served host: {cname}\n"
        f"serve run: {run_id}\n"
        f"at: {when}\n")


def tag_served_state(cwd, base_sha, cname=STAGING_HOST, run_id=None,
                     remote="origin"):
    """Stamp the served state with the review tag, failing soft.

    Returns a one-line report either way. Nothing here raises and
    nothing here can: the serve branch has already landed when this
    runs, so tag bookkeeping must never turn a good serve red.
    """
    run_id = run_id or os.environ.get("GITHUB_RUN_ID") or "local"
    name = review_tag_name(base_sha)
    # ls-remote exits 0 whether or not the ref matched, so existence is
    # read from its output, not its status code.
    ok, out = _git("ls-remote", remote, f"refs/tags/{name}", cwd=cwd)
    if not (ok and out):  # no remote (test world): fall back to local ref
        ok, _ = _git("show-ref", "--verify", f"refs/tags/{name}", cwd=cwd)
    if ok:
        return f"review tag {name} already exists on the served sha (no-op)"
    ok, why = _git(
        *_commit_identity(cwd), "tag", "-a", name, base_sha,
        "-m", _review_annotation(base_sha, cname, run_id), cwd=cwd)
    if not ok:
        return (f"review tag not created, serve unaffected "
                f"(bookkeeping): {why}")
    ok, why = _git("push", remote, f"refs/tags/{name}", cwd=cwd)
    if not ok:
        return (f"review tag {name} exists locally but {remote} refused "
                f"it, serve unaffected (bookkeeping): {why}")
    return (f"review tag {name} pushed, pointing at the fork-main "
            f"commit the serve was generated from")


def main():
    parser = argparse.ArgumentParser(
        description="Prepare (and optionally push) the staging serve branch.")
    parser.add_argument("--cname", default=STAGING_HOST,
                        help="hostname the serve branch claims")
    parser.add_argument("--src-docs", default=os.path.join(ROOT, "docs"),
                        help="the committed docs/ tree to serve")
    parser.add_argument("--branch", default=SERVE_BRANCH,
                        help="generated serve branch name")
    parser.add_argument("--review-source", default=REVIEW_SOURCE,
                        help="the committed round review source rendered "
                             "into review.html (default: staging/review.yaml)")
    parser.add_argument("--push", action="store_true", default=False,
                        help="commit the tree onto the serve branch and "
                             "push (default: prepare and verify only)")
    parser.add_argument("--remote", default="origin",
                        help="remote the serve branch pushes to (row 141: "
                             "its push URL must name the staging fork — on "
                             "a local checkout pass --remote staging-fork; "
                             "on the fork's CI the checkout origin IS the "
                             "fork, so the default holds)")
    args = parser.parse_args()

    require_fresh(release_check.fresh_tree_diffs(args.src_docs))
    dst = tempfile.mkdtemp(prefix="psp-serve-")
    try:
        base_sha = _git("rev-parse", "HEAD", cwd=ROOT)[1]
        pages = prepare_serve_tree(args.src_docs, dst, args.cname,
                                   base_sha=base_sha,
                                   review_source=args.review_source)
        if args.push:
            sha = push_serve_branch(dst, args.branch, ROOT, base_sha,
                                    cname=args.cname, remote=args.remote)
            print(f"staging serve: {pages} pages on {args.branch} "
                  f"({sha[:12]}) claiming {args.cname}, built from "
                  f"{base_sha[:12]}, pushed to {args.remote}")
        else:
            print(f"staging serve: {pages} pages prepared in {dst} "
                  f"claiming {args.cname}, built from {base_sha[:12]} "
                  "(not pushed)")
    finally:
        shutil.rmtree(dst, ignore_errors=True)


if __name__ == "__main__":
    main()
