#!/usr/bin/env node
/*
 * Raw render measurements for the deterministic layout guards.
 *
 * tools/guard_visual.py and tools/guard_baseline.py own every rule and every
 * verdict. This file only opens one pinned Chromium, renders each page at each
 * width, and returns the facts the rules read: viewport and document sizes,
 * the rect of every declared region, every offscreen or overflowing element,
 * every interactive target, every zero-area painted element, every CSS grid's
 * used column count and child spans, font metrics, axe violations, and an
 * optional full-page PNG.
 *
 * Determinism choices live here, once:
 *   - one pinned Playwright + Chromium (package.json), no system browser;
 *   - external requests are blocked, so unpkg/OSM cannot change a run and the
 *     map pages render their own committed shell, not a remote widget;
 *   - scrollbars are hidden and font hinting/lcd text are off, so the Linux
 *     and macOS rasterizers differ as little as Chromium allows;
 *   - fonts and images are awaited, the page is scrolled once to fire lazy
 *     loads, then returned to the top before measurement;
 *   - animations and transitions are disabled before measuring or shooting.
 *
 * The plan and the output are JSON:
 *   node tools/guard_collect.mjs --plan plan.json --out measurements.json
 */
import { createRequire } from "node:module";
import fs from "node:fs";

const require = createRequire(import.meta.url);

function parseArgs(argv) {
  const args = { plan: null, out: null, workers: 4 };
  for (let i = 2; i < argv.length; i += 1) {
    const key = argv[i];
    const value = argv[i + 1];
    if (key === "--plan") { args.plan = value; i += 1; }
    else if (key === "--out") { args.out = value; i += 1; }
    else if (key === "--workers") { args.workers = Number(value); i += 1; }
    else throw new Error(`unknown argument: ${key}`);
  }
  if (!args.plan || !args.out) throw new Error("--plan and --out are required");
  return args;
}

function loadPlaywright() {
  try {
    return require("playwright");
  } catch (error) {
    throw new Error(
      "playwright is not installed in this checkout: run `npm ci` (package.json " +
      "pins the browser stack) and `npx playwright install chromium`.\n" +
      String(error.message || error)
    );
  }
}

const MEASURE = () => {
  const EPS = 1;
  const visible = (el) => {
    if (!el || el.nodeType !== 1) return false;
    if (typeof el.checkVisibility === "function") {
      try {
        return el.checkVisibility({
          checkOpacity: true,
          checkVisibilityCSS: true,
          contentVisibilityAuto: true,
          opacityProperty: true,
          visibilityProperty: true,
        });
      } catch (error) {
        /* older engines: fall through to the manual test */
      }
    }
    const style = getComputedStyle(el);
    return style.display !== "none" && style.visibility !== "hidden" &&
      Number(style.opacity) > 0;
  };
  const rectOf = (el) => {
    if (!el) return null;
    const r = el.getBoundingClientRect();
    return {
      x: Math.round(r.left * 100) / 100,
      y: Math.round(r.top * 100) / 100,
      w: Math.round(r.width * 100) / 100,
      h: Math.round(r.height * 100) / 100,
      right: Math.round(r.right * 100) / 100,
      bottom: Math.round(r.bottom * 100) / 100,
    };
  };
  const pathOf = (el) => {
    const parts = [];
    let node = el;
    while (node && node.nodeType === 1 && parts.length < 6) {
      let part = node.tagName.toLowerCase();
      if (node.id) {
        part += `#${node.id}`;
        parts.unshift(part);
        break;
      }
      if (node.classList && node.classList.length) {
        part += "." + [...node.classList].slice(0, 3).join(".");
      }
      const parent = node.parentElement;
      if (parent) {
        const same = [...parent.children].filter((child) => child.tagName === node.tagName);
        if (same.length > 1) part += `:nth-of-type(${same.indexOf(node) + 1})`;
      }
      parts.unshift(part);
      node = node.parentElement;
    }
    return parts.join(" > ");
  };
  const directText = (el) => {
    let text = "";
    for (const child of el.childNodes) {
      if (child.nodeType === 3) text += child.nodeValue;
    }
    return text.trim();
  };
  const inTextFlow = (el) => {
    const display = getComputedStyle(el).display;
    if (!["inline", "inline-block", "inline-flex"].includes(display)) return false;
    const block = el.closest("p, li, td, th, figcaption, h1, h2, h3, h4, h5, h6, blockquote");
    if (!block) return false;
    return directText(block).length > 0 || block.querySelector("a") === el;
  };

  const exceptionSelectors = window.__guardExceptionSelectors || [];
  const matchedExceptions = (el) => exceptionSelectors.filter((selector) => {
    try {
      return el.matches(selector);
    } catch (error) {
      return false;
    }
  });

  const html = document.documentElement;
  const body = document.body;
  const scrolling = document.scrollingElement || html;
  const vw = window.innerWidth;

  const header = document.querySelector("header.masthead, header.site, header");
  const h1 = document.querySelector("h1");
  const main = document.querySelector("main#content, main");
  const footer = document.querySelector("footer.footer, footer");

  const offscreen = [];
  const interactive = [];
  const zeroArea = [];
  const brokenImages = [];
  const gridFacts = [];
  const all = document.querySelectorAll("body *");
  for (const el of all) {
    if (el === body || el === html) continue;
    if (!visible(el)) continue;
    const rect = rectOf(el);
    if (!rect) continue;
    const tag = el.tagName.toLowerCase();
    const selector = pathOf(el);

    if (rect.right > vw + EPS || rect.x < -EPS) {
      offscreen.push({
        selector,
        tag,
        side: rect.right > vw + EPS ? "right" : "left",
        rect,
        position: getComputedStyle(el).position,
        exceptions: matchedExceptions(el),
      });
    }

    const isInteractive = el.matches(
      'a[href], button, input:not([type="hidden"]), select, textarea, summary, ' +
      '[role="button"], [role="link"], [tabindex]:not([tabindex="-1"]), label[for]'
    );
    if (isInteractive) {
      let controlRect = null;
      if (tag === "label") {
        const forId = el.getAttribute("for");
        const control = forId
          ? document.getElementById(forId)
          : el.querySelector("input, select, textarea, button");
        controlRect = rectOf(control);
      }
      interactive.push({
        selector,
        tag,
        rect,
        inlineText: inTextFlow(el),
        type: el.getAttribute("type") || "",
        role: el.getAttribute("role") || "",
        controlRect,
        exceptions: matchedExceptions(el),
      });
    }

    const paints = directText(el).length > 0 ||
      ["img", "svg", "video", "canvas", "button", "a"].includes(tag);
    if (paints && (rect.w < 1 || rect.h < 1)) {
      zeroArea.push({ selector, tag, rect, exceptions: matchedExceptions(el) });
    }

    if (tag === "img" && el.complete && el.naturalWidth === 0) {
      brokenImages.push({ selector, src: el.getAttribute("src") || "" });
    }
  }

  for (const el of document.querySelectorAll("body *")) {
    if (!visible(el)) continue;
    const style = getComputedStyle(el);
    if (!["grid", "inline-grid"].includes(style.display)) continue;
    const tracks = style.gridTemplateColumns.split(/\s+/).filter((value) =>
      value && value !== "none" && !value.startsWith("["));
    const columns = tracks.length;
    if (columns < 2) continue;
    const children = [...el.children].filter((child) => {
      if (!visible(child)) return false;
      const position = getComputedStyle(child).position;
      return position !== "absolute" && position !== "fixed";
    });
    if (children.length < 2) continue;
    const rect = el.getBoundingClientRect();
    const padLeft = parseFloat(style.paddingLeft) || 0;
    const padRight = parseFloat(style.paddingRight) || 0;
    const borderLeft = parseFloat(style.borderLeftWidth) || 0;
    const borderRight = parseFloat(style.borderRightWidth) || 0;
    const gap = parseFloat(style.columnGap) || 0;
    const sizes = tracks.map((track) => parseFloat(track)).filter((value) => Number.isFinite(value));
    if (sizes.length !== columns) continue;
    const innerLeft = rect.left + borderLeft + padLeft;
    const innerRight = rect.right - borderRight - padRight;
    const innerWidth = innerRight - innerLeft;
    const totalGap = gap * (columns - 1);
    const totalTrack = sizes.reduce((sum, value) => sum + value, 0);
    let widths = sizes;
    if (Math.abs(totalTrack - (innerWidth - totalGap)) > 2) {
      /* auto-fit can report the minmax floor while the used tracks stretch;
         rescale proportionally so track boundaries still line up. */
      const scale = (innerWidth - totalGap) / totalTrack;
      if (!Number.isFinite(scale) || scale <= 0) continue;
      widths = sizes.map((value) => value * scale);
    }
    const lefts = [];
    let cursor = innerLeft;
    for (let i = 0; i < columns; i += 1) {
      lefts.push(cursor);
      cursor += widths[i] + gap;
    }
    const bounds = lefts.map((left, index) => ({
      left,
      right: left + widths[index],
    }));
    const childRects = children
      .map((child) => child.getBoundingClientRect())
      .filter((rect) => rect.width >= 1 && rect.height >= 1);
    if (!childRects.length) continue;
    const columnOf = (rect) => {
      let first = -1;
      let last = -1;
      for (let i = 0; i < bounds.length; i += 1) {
        const overlap = Math.min(rect.right, bounds[i].right) -
          Math.max(rect.left, bounds[i].left);
        if (overlap > 1) {
          if (first === -1) first = i;
          last = i;
        }
      }
      return first === -1 ? [0, 0] : [first, last];
    };
    const rawTops = childRects.map((rect) =>
      Math.round(rect.top * 10) / 10).sort((a, b) => a - b);
    const rowTops = [];
    for (const top of rawTops) {
      if (!rowTops.length || top - rowTops[rowTops.length - 1] > 8) {
        rowTops.push(top);
      }
    }
    const rowOf = (rect) => {
      let first = 0;
      let last = 0;
      for (let i = 0; i < rowTops.length; i += 1) {
        if (rowTops[i] <= rect.top + 1) first = i;
        if (rowTops[i] < rect.bottom - 1) last = i;
      }
      return [first, last];
    };
    const matrix = Array.from({ length: rowTops.length },
      () => Array(columns).fill(false));
    const spans = [];
    for (const childRect of childRects) {
      const [firstCol, lastCol] = columnOf(childRect);
      const [firstRow, lastRow] = rowOf(childRect);
      spans.push(lastCol - firstCol + 1);
      for (let row = firstRow; row <= lastRow; row += 1) {
        for (let col = firstCol; col <= lastCol; col += 1) {
          if (matrix[row]) matrix[row][col] = true;
        }
      }
    }
    const cells = matrix.length * columns;
    const filled = matrix.reduce((sum, row) =>
      sum + row.filter(Boolean).length, 0);
    gridFacts.push({
      selector: pathOf(el),
      columns,
      tracks: sizes.map((value) => Math.round(value * 100) / 100),
      gap,
      children: children.length,
      rows: matrix.length,
      spans,
      cells,
      filled,
      holes: cells - filled,
      rect: rectOf(el),
      exceptions: matchedExceptions(el),
    });
  }

  const boxSelectors = window.__guardBoxSelectors || [];
  const boxes = [];
  for (const boxSelector of boxSelectors) {
    let index = 0;
    for (const el of document.querySelectorAll(boxSelector)) {
      if (!visible(el)) continue;
      const rect = rectOf(el);
      if (!rect || (rect.w < 1 && rect.h < 1)) continue;
      boxes.push({
        selector: boxSelector,
        index,
        rect,
        justifyContent: getComputedStyle(el).justifyContent,
      });
      index += 1;
    }
  }

  const seedSelectors = window.__guardSeeds || [];
  const seeds = [];
  for (const seedSelector of seedSelectors) {
    const nodes = [...document.querySelectorAll(seedSelector)];
    if (!nodes.length) continue;
    seeds.push({
      selector: seedSelector,
      elements: nodes.map((el) => {
        const style = getComputedStyle(el);
        return {
          selector: pathOf(el),
          rect: rectOf(el),
          visible: visible(el),
          display: style.display,
          visibility: style.visibility,
          opacity: style.opacity,
          exceptions: matchedExceptions(el),
        };
      }),
    });
  }

  const typeSelectors = window.__guardTypeSelectors || [];
  const typeFacts = [];
  for (const selector of typeSelectors) {
    let seen = 0;
    for (const el of document.querySelectorAll(selector)) {
      if (!visible(el)) continue;
      const style = getComputedStyle(el);
      typeFacts.push({
        selector,
        index: seen,
        fontSize: style.fontSize,
        lineHeight: style.lineHeight,
        fontFamily: style.fontFamily,
        rect: rectOf(el),
      });
      seen += 1;
      if (seen >= 2) break;
    }
  }

  const textLength = (document.body.innerText || "").trim().length;
  const bodyRect = rectOf(body);
  const mainRect = rectOf(main);
  const mapShell = document.querySelector("#map");
  const mapRect = rectOf(mapShell);
  const painted =
    !!bodyRect && bodyRect.w > 1 && bodyRect.h > 1 &&
    ((!!mainRect && mainRect.w > 1 && mainRect.h > 1) ||
     (!!mapRect && mapRect.w > 1 && mapRect.h > 1)) &&
    textLength > 20;

  const footerStyle = footer ? getComputedStyle(footer) : null;
  return {
    doc: {
      innerWidth: vw,
      innerHeight: window.innerHeight,
      clientWidth: html.clientWidth,
      scrollWidth: scrolling.scrollWidth,
      scrollHeight: scrolling.scrollHeight,
      bodyRect,
      htmlRect: rectOf(html),
    },
    header: header ? {
      selector: pathOf(header),
      rect: rectOf(header),
      position: getComputedStyle(header).position,
      h1: h1 ? { selector: pathOf(h1), rect: rectOf(h1) } : null,
    } : { selector: null, rect: null, position: null, h1: h1 ? { rect: rectOf(h1) } : null },
    main: main ? { selector: pathOf(main), rect: mainRect } : null,
    mapShell: mapShell ? { selector: pathOf(mapShell), rect: mapRect } : null,
    footer: footer ? {
      selector: pathOf(footer),
      rect: rectOf(footer),
      background: footerStyle.backgroundColor,
      gapBelow: Math.round((scrolling.scrollHeight - rectOf(footer).bottom) * 100) / 100,
      shortPage: scrolling.scrollHeight <= window.innerHeight + EPS,
      reachesBottom: rectOf(footer).bottom >= window.innerHeight - EPS,
    } : null,
    offscreen,
    interactive,
    zeroArea,
    brokenImages,
    grids: gridFacts,
    seeds,
    boxes,
    type: typeFacts,
    textLength,
    painted,
  };
};

async function renderCapture(context, page, job, plan, axePath) {
  let lastError = null;
  for (let attempt = 1; attempt <= 2; attempt += 1) {
    try {
      return await renderCaptureOnce(context, page, job, plan, axePath);
    } catch (error) {
      lastError = error;
      /* A background-tab or lazy-load race is not a site finding, but it is
         never silent either: one clean retry, then the capture fails loud. */
      if (attempt === 1) {
        await page.waitForTimeout(150);
      }
    }
  }
  throw lastError;
}

async function renderCaptureOnce(context, page, job, plan, axePath) {
  const localFailures = [];
  const onFailed = (request) => {
    try {
      const target = new URL(request.url());
      if (target.hostname === "127.0.0.1" || target.hostname === "localhost") {
        localFailures.push({
          url: request.url(),
          error: request.failure() ? request.failure().errorText : "unknown",
        });
      }
    } catch (error) {
      /* a malformed URL is not a local resource */
    }
  };
  page.on("requestfailed", onFailed);
  try {
    return await captureFacts(page, job, plan, axePath, localFailures);
  } finally {
    page.off("requestfailed", onFailed);
  }
}

async function captureFacts(page, job, plan, axePath, localFailures) {
  await page.setViewportSize({ width: job.width, height: plan.viewportHeight || 900 });
  const url = `${plan.base}${job.page}?guard=${Date.now()}-${Math.random()}`;
  await page.goto(url, { waitUntil: "load", timeout: 30000 });
  await page.waitForFunction(() => document.readyState === "complete",
    null, { timeout: 10000 });
  if (plan.requireStylesheet && job.profile === "site") {
    const styled = await page.evaluate(() => [...document.styleSheets].some(
      (sheet) => sheet.href && sheet.href.endsWith("styles.css")));
    if (!styled) throw new Error(`${job.page} at ${job.width}: site stylesheet never applied`);
  }
  await page.evaluate(async () => {
    if (document.fonts && document.fonts.ready) await document.fonts.ready;
    document.querySelectorAll('img[loading="lazy"]').forEach((img) => {
      img.loading = "eager";
    });
    const root = document.documentElement;
    const priorBehavior = root.style.scrollBehavior;
    root.style.scrollBehavior = "auto";
    const step = Math.max(200, window.innerHeight);
    const height = Math.max(document.body.scrollHeight, root.scrollHeight);
    for (let y = 0; y < height; y += step) {
      window.scrollTo({ top: y, left: 0, behavior: "instant" });
      await new Promise((resolve) => setTimeout(resolve, 30));
    }
    window.scrollTo({ top: 0, left: 0, behavior: "instant" });
    root.style.scrollBehavior = priorBehavior;
    await new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(resolve)));
    const deadline = Date.now() + 3000;
    while (window.scrollY !== 0 && Date.now() < deadline) {
      await new Promise((resolve) => setTimeout(resolve, 30));
    }
    const imageDeadline = Date.now() + 10000;
    while (Date.now() < imageDeadline) {
      const pending = [...document.images].filter((img) =>
        img.getAttribute("src") && !img.complete);
      if (!pending.length) break;
      await new Promise((resolve) => setTimeout(resolve, 50));
    }
    await Promise.all([...document.images].map((img) =>
      img.decode().catch(() => {})));
    if (document.fonts && document.fonts.ready) await document.fonts.ready;
  });
  await page.addStyleTag({
    content: "*,*::before,*::after{animation:none!important;transition:none!important;caret-color:transparent!important}",
  });
  if (localFailures.length) {
    throw new Error(
      `${job.page} at ${job.width}: local resource failed (${localFailures
        .slice(0, 3).map((item) => `${item.url.split("/").pop()}: ${item.error}`)
        .join("; ")})`
    );
  }
  await page.waitForTimeout(plan.settleMs || 150);
  await page.evaluate((config) => {
    window.__guardTypeSelectors = config.typeSelectors;
    window.__guardSeeds = config.seeds;
    window.__guardExceptionSelectors = config.exceptionSelectors;
    window.__guardBoxSelectors = config.boxSelectors;
  }, {
    typeSelectors: plan.typeSelectors || [],
    seeds: plan.seeds || [],
    exceptionSelectors: plan.exceptionSelectors || [],
    boxSelectors: plan.boxSelectors || [],
  });
  const facts = await page.evaluate(MEASURE);
  if (!facts.painted) {
    throw new Error(
      `${job.page} at ${job.width}: capture never painted ` +
      `(textLength=${facts.textLength}, body=${JSON.stringify(facts.doc.bodyRect)}, ` +
      `main=${JSON.stringify(facts.main && facts.main.rect)}, map=${JSON.stringify(facts.mapShell && facts.mapShell.rect)})`
    );
  }
  if (plan.axe) {
    await page.addScriptTag({ path: axePath });
    const results = await page.evaluate(async () => {
      return axe.run(document, { resultTypes: ["violations"] });
    });
    facts.axe = {
      violations: results.violations
        .filter((violation) => ["serious", "critical"].includes(violation.impact))
        .map((violation) => ({
          id: violation.id,
          impact: violation.impact,
          help: violation.help,
          nodes: violation.nodes.slice(0, 20).map((node) => ({
            target: node.target,
            html: (node.html || "").slice(0, 240),
            failureSummary: (node.failureSummary || "").slice(0, 400),
          })),
          nodeCount: violation.nodes.length,
        })),
    };
  }
  const shot = (plan.shots || []).find((item) => item.page === job.page && item.width === job.width);
  if (shot) {
    await page.screenshot({
      path: shot.path,
      fullPage: true,
      animations: "disabled",
      caret: "hide",
      scale: "device",
    });
    const stat = fs.statSync(shot.path);
    if (!stat.size) throw new Error(`no screenshot bytes for ${job.page} at ${job.width}`);
    facts.screenshot = { path: shot.path, bytes: stat.size };
  }
  facts.page = job.page;
  facts.width = job.width;
  facts.profile = job.profile;
  return facts;
}

async function main() {
  const args = parseArgs(process.argv);
  const plan = JSON.parse(fs.readFileSync(args.plan, "utf8"));
  const { chromium } = loadPlaywright();
  const axePath = require.resolve("axe-core/axe.min.js");
  const launchArgs = [
    "--hide-scrollbars",
    "--force-color-profile=srgb",
    "--font-render-hinting=none",
    "--disable-lcd-text",
  ];
  if (process.platform === "linux") launchArgs.push("--disable-dev-shm-usage");
  const browser = await chromium.launch({
    headless: true,
    args: launchArgs,
  });
  const jobs = [];
  for (const width of plan.widths) {
    for (const page of plan.pages) {
      jobs.push({ page: page.path, profile: page.profile || "site", width });
    }
  }
  const captures = [];
  const errors = [];
  let cursor = 0;
  const workerCount = Math.max(1, Math.min(args.workers, jobs.length));
  const workers = Array.from({ length: workerCount }, async () => {
    const context = await browser.newContext({
      viewport: { width: 412, height: plan.viewportHeight || 900 },
      deviceScaleFactor: plan.deviceScaleFactor || 1,
      reducedMotion: "reduce",
      colorScheme: "light",
      locale: "en-US",
      timezoneId: "UTC",
    });
    const page = await context.newPage();
    await page.route("**/*", (route) => {
      const target = new URL(route.request().url());
      if (target.hostname === "127.0.0.1" || target.hostname === "localhost") {
        route.continue();
      } else {
        route.abort();
      }
    });
    try {
      for (;;) {
        const index = cursor;
        cursor += 1;
        if (index >= jobs.length) break;
        const job = jobs[index];
        try {
          captures.push(await renderCapture(context, page, job, plan, axePath));
        } catch (error) {
          errors.push({ page: job.page, width: job.width, error: String(error.message || error) });
        }
      }
    } finally {
      await context.close();
    }
  });
  await Promise.all(workers);
  await browser.close();
  captures.sort((a, b) => a.page.localeCompare(b.page) || a.width - b.width);
  const payload = { ok: errors.length === 0, captures, errors };
  fs.writeFileSync(args.out, JSON.stringify(payload, null, 2) + "\n");
  if (errors.length) {
    process.stderr.write(`${errors.length} capture(s) failed:\n`);
    for (const error of errors) {
      process.stderr.write(`  ${error.page} @ ${error.width}: ${error.error}\n`);
    }
    process.exitCode = 2;
  }
}

main().catch((error) => {
  process.stderr.write(String(error && error.stack ? error.stack : error) + "\n");
  process.exit(2);
});
