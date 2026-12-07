import assert from "node:assert/strict";
import { mkdirSync, mkdtempSync, readFileSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import test from "node:test";
import {
  appNameFromHost,
  createHeadInjector as createHeadInjectorWithWorkspace,
  xCreatorHeadTags,
  injectPwaHead as injectPwaHeadWithWorkspace,
  isDocumentPath,
  isInstallQuery,
  publicAppHost,
  pwaHeadTags,
  renderWebManifest,
  resolveOgCardAsset,
  snapshotOgIdentity,
  stripInstallParams,
} from "./pwa-shared.mjs";
import { renderInstallPage } from "./pwa-plugin.mjs";

const TEMPLATE_ROOT = join(dirname(fileURLToPath(import.meta.url)), "..");
const EMPTY_WORKSPACE = mkdtempSync(join(tmpdir(), "pwa-tests-"));

const injectPwaHead = (html, context = {}) =>
  injectPwaHeadWithWorkspace(html, { cwd: EMPTY_WORKSPACE, ...context });

const createHeadInjector = (context = {}) =>
  createHeadInjectorWithWorkspace({ cwd: EMPTY_WORKSPACE, ...context });

test("injects before </head>", () => {
  const out = injectPwaHead("<html><head><title>x</title></head><body></body></html>");
  assert.match(out, /rel="manifest"/);
  assert.match(out, /apple-touch-icon/);
  assert.ok(out.indexOf("manifest") < out.indexOf("</head>"));
});

test("omits x:creator tags without both creator values", () => {
  assert.deepEqual(xCreatorHeadTags("", "42"), []);
  assert.deepEqual(xCreatorHeadTags("@alice", ""), []);
  const out = injectPwaHead("<html><head></head></html>", {
    appName: "Demo",
    projectId: "",
    creator: "@alice",
    creatorId: "",
  });
  assert.doesNotMatch(out, /property="x:creator"/);
});

test("injects x:creator tags when both creator values are set", () => {
  const out = injectPwaHead("<html><head></head></html>", {
    appName: "Demo",
    projectId: "",
    creator: "@alice",
    creatorId: "42",
  });
  assert.match(out, /property="x:creator" content="@alice"/);
  assert.match(out, /property="x:creator:id" content="42"/);
});

test("escapes x:creator values", () => {
  const tags = xCreatorHeadTags('"><script>', '1" onclick="alert(1)');
  assert.equal(tags[0], '<meta property="x:creator" content="&quot;&gt;&lt;script&gt;">');
  assert.equal(tags[1], '<meta property="x:creator:id" content="1&quot; onclick=&quot;alert(1)">');
});

test("does not duplicate x:creator tags", () => {
  const ctx = { appName: "Demo", projectId: "", creator: "@alice", creatorId: "42" };
  const once = injectPwaHead("<html><head></head></html>", ctx);
  const twice = injectPwaHead(once, ctx);
  assert.equal(once, twice);
  assert.equal(twice.split('property="x:creator" content=').length - 1, 1);
  assert.equal(twice.split('property="x:creator:id"').length - 1, 1);
});

test("document metadata overwrites share-card metas and always sets og:title", () => {
  const html =
    '<html><head><title>Hello World</title><meta property="og:title" content="Old"><meta name="twitter:card" content="summary"></head></html>';
  const out = injectPwaHead(html, { appName: "Wild Race" });
  assert.match(out, /name="twitter:card" content="summary_large_image"/);
  assert.match(out, /property="og:title" content="Hello World"/);
  assert.doesNotMatch(out, /content="Old"/);
  assert.doesNotMatch(out, /content="summary"/);
  assert.equal(out.split('name="twitter:card"').length - 1, 1);
  assert.equal(out.split('property="og:title"').length - 1, 1);
  assert.doesNotMatch(out, /property="og:image"/);
});

test("does not duplicate twitter:card or og:title", () => {
  const once = injectPwaHead("<html><head><title>Hello World</title></head></html>");
  const twice = injectPwaHead(once);
  assert.equal(once, twice);
  assert.equal(twice.split('name="twitter:card"').length - 1, 1);
  assert.equal(twice.split('property="og:title"').length - 1, 1);
});

test("a baked site.image is treated as a custom card", () => {
  const out = injectPwaHead("<html><head></head></html>", {
    host: "wild-race.example.test",
    cwd: mkdtempSync(join(tmpdir(), "pwa-og-image-only-")),
    site: { title: "Wild Race", image: "/og.jpg" },
  });
  assert.match(out, /property="og:image" content="https:\/\/wild-race\.example\.test\/og\.jpg"/);
  assert.doesNotMatch(out, /og\.example\.test/);
});

test("baked identity does not need a workspace filesystem", () => {
  const empty = mkdtempSync(join(tmpdir(), "pwa-og-empty-"));
  const out = injectPwaHead("<html><head></head></html>", {
    host: "wild-race.example.test",
    cwd: empty,
    site: { title: "Pixel Nova", type: "x:game", card: "custom" },
  });
  assert.match(out, /property="og:title" content="Pixel Nova"/);
  assert.match(out, /property="og:type" content="x:game"/);
  assert.match(out, /property="og:image" content="https:\/\/wild-race\.example\.test\/og\.jpg"/);
  assert.doesNotMatch(out, /og\.example\.test/);
});

test("a public card file wins over a baked site without card=custom", () => {
  // Deploy middleware always passes a baked `site`. If that snapshot missed
  // the file, public/og.jpg must still beat an absent image.
  const root = mkdtempSync(join(tmpdir(), "pwa-og-card-"));
  mkdirSync(join(root, "public"));
  writeFileSync(join(root, "public/og.jpg"), "x");
  const out = injectPwaHead("<html><head></head></html>", {
    host: "wild-race.example.test",
    cwd: root,
    site: {},
  });
  assert.match(out, /property="og:image" content="https:\/\/wild-race\.example\.test\/og\.jpg"/);
  assert.doesNotMatch(out, /og\.example\.test/);
});

test("public/og.png wins when jpg is absent", () => {
  const root = mkdtempSync(join(tmpdir(), "pwa-og-png-"));
  mkdirSync(join(root, "public"));
  writeFileSync(join(root, "public/og.png"), "x");
  const out = injectPwaHead("<html><head></head></html>", {
    host: "wild-race.example.test",
    cwd: root,
    site: { title: "Wild Race" },
  });
  assert.match(out, /property="og:image" content="https:\/\/wild-race\.example\.test\/og\.png"/);
  assert.doesNotMatch(out, /og\.example\.test/);
});

test("resolveOgCardAsset: disk file, then bake, then empty (placeholder)", () => {
  const empty = mkdtempSync(join(tmpdir(), "pwa-og-none-"));
  assert.equal(resolveOgCardAsset({}, empty), "");
  assert.equal(resolveOgCardAsset({ title: "X" }, empty), "");

  const baked = resolveOgCardAsset({ card: "custom", image: "/og.jpg" }, empty);
  assert.equal(baked, "/og.jpg");

  const root = mkdtempSync(join(tmpdir(), "pwa-og-disk-"));
  mkdirSync(join(root, "public"));
  writeFileSync(join(root, "public/og.jpg"), "x");
  assert.equal(resolveOgCardAsset({}, root), "/og.jpg");
  assert.equal(resolveOgCardAsset({ card: "custom", image: "/other.png" }, root), "/og.jpg");
});

test("snapshotOgIdentity stamps card=custom from a public card file", () => {
  const root = mkdtempSync(join(tmpdir(), "pwa-og-snap-"));
  mkdirSync(join(root, "public"));
  writeFileSync(join(root, "public/og.jpg"), "x");
  const { site } = snapshotOgIdentity(root);
  assert.equal(site.card, "custom");
  assert.equal(site.image, "/og.jpg");
  assert.equal(site.banner, undefined);
});

test("snapshotOgIdentity stamps banner from public/x-banner.jpg", () => {
  const root = mkdtempSync(join(tmpdir(), "pwa-og-banner-"));
  mkdirSync(join(root, "public"));
  writeFileSync(join(root, "public/x-banner.jpg"), "x");
  const { site } = snapshotOgIdentity(root);
  assert.equal(site.banner, "/x-banner.jpg");
});

test("emits x:game:image for a public host when site.banner is set", () => {
  const html = '<html><head><meta property="x:game:image" content="old"></head></html>';
  const out = injectPwaHead(html, {
    host: "wild-race.example.test",
    site: { title: "Wild Race", type: "x:game", card: "custom", banner: "/x-banner.jpg" },
  });
  assert.match(
    out,
    /property="x:game:image" content="https:\/\/wild-race\.example\.test\/x-banner\.jpg"/,
  );
  assert.match(out, /property="x:game:image:width" content="1200"/);
  assert.match(out, /property="x:game:image:height" content="264"/);
  assert.doesNotMatch(out, /content="old"/);
  assert.equal(out.split('property="x:game:image"').length - 1, 1);
});

test("does not emit x:game:image without a public host or banner", () => {
  const noHost = injectPwaHead("<html><head></head></html>", {
    site: { banner: "/x-banner.jpg" },
  });
  assert.doesNotMatch(noHost, /x:game:image/);
  const noBanner = injectPwaHead("<html><head></head></html>", {
    host: "wild-race.example.test",
    site: { type: "x:game", card: "custom" },
  });
  assert.doesNotMatch(noBanner, /x:game:image/);
});

test("site title AgentEats is a real name, not a sentinel", () => {
  const out = injectPwaHead("<html><head></head></html>", {
    host: "wild-race.example.test",
    site: { title: "AgentEats" },
  });
  assert.match(out, /property="og:title" content="AgentEats"/);
});

test("a public hostname does not override the workshop identity", () => {
  const out = injectPwaHead("<html><head></head></html>", {
    host: "wild-race.example.test",
  });
  assert.match(out, /property="og:title" content="AgentEats"/);
});

test("rejects Vercel system hosts as og:image origins", () => {
  assert.equal(
    publicAppHost("01a020b6-803a-71a2-bb47-e2bec57eb9a2-662k8x1l1-xai-org.vercel.app"),
    "",
  );
  assert.equal(publicAppHost("demo.vercel.app:443"), "");
  assert.equal(publicAppHost("vercel.app"), "");
  assert.equal(publicAppHost("wild-race.example.test"), "wild-race.example.test");
});

test("published VITE_PUBLIC_HOSTNAME wins over request Host for og:image", () => {
  const prev = process.env.VITE_PUBLIC_HOSTNAME;
  process.env.VITE_PUBLIC_HOSTNAME = "plum-plaza-reef-dream.example.test";
  try {
    const vercelHost = injectPwaHead("<html><head><title>RACK</title></head></html>", {
      host: "01a020b6-803a-71a2-bb47-e2bec57eb9a2-662k8x1l1-xai-org.vercel.app",
      site: { title: "RACK", card: "custom" },
    });
    assert.match(
      vercelHost,
      /property="og:image" content="https:\/\/plum-plaza-reef-dream\.example\.test\/og\.jpg"/,
    );
    assert.doesNotMatch(vercelHost, /vercel\.app/);

    const otherPublicHost = injectPwaHead("<html><head><title>RACK</title></head></html>", {
      host: "custom.example.com",
      site: { title: "RACK", card: "custom" },
    });
    assert.match(
      otherPublicHost,
      /property="og:image" content="https:\/\/plum-plaza-reef-dream\.example\.test\/og\.jpg"/,
    );
    assert.doesNotMatch(otherPublicHost, /custom\.example\.com/);
  } finally {
    if (prev === undefined) delete process.env.VITE_PUBLIC_HOSTNAME;
    else process.env.VITE_PUBLIC_HOSTNAME = prev;
  }
});

test("vercel Host without a public hostname emits no og:image", () => {
  const prev = process.env.VITE_PUBLIC_HOSTNAME;
  delete process.env.VITE_PUBLIC_HOSTNAME;
  try {
    const out = injectPwaHead("<html><head><title>RACK</title></head></html>", {
      host: "01a020b6-803a-71a2-bb47-e2bec57eb9a2-662k8x1l1-xai-org.vercel.app",
      site: { title: "RACK", card: "custom" },
    });
    assert.doesNotMatch(out, /property="og:image"/);
    assert.doesNotMatch(out, /vercel\.app/);
  } finally {
    if (prev === undefined) delete process.env.VITE_PUBLIC_HOSTNAME;
    else process.env.VITE_PUBLIC_HOSTNAME = prev;
  }
});

test("missing share cards do not fall back to an external image service", () => {
  const withoutCard = injectPwaHead("<html><head></head></html>", {
    host: "agenteats.example.test",
    site: { title: "AgentEats", color: "#FF6200" },
  });
  assert.doesNotMatch(withoutCard, /property="og:image/);

  const custom = injectPwaHead("<html><head></head></html>", {
    host: "agenteats.example.test",
    site: { title: "AgentEats", card: "custom" },
  });
  assert.match(custom, /property="og:image" content="https:\/\/agenteats\.example\.test\/og\.jpg"/);
});

test("document title entities are not double-escaped on og:title", () => {
  const out = injectPwaHead("<html><head><title>Cats &amp; Dogs</title></head></html>");
  assert.match(out, /property="og:title" content="Cats &amp; Dogs"/);
  assert.doesNotMatch(out, /Cats &amp;amp; Dogs/);
});

test("site.json title wins over the host slug", () => {
  const out = injectPwaHead("<html><head></head></html>", {
    host: "wild-race.example.test",
    site: { title: "Pixel Nova" },
  });
  assert.match(out, /property="og:title" content="Pixel Nova"/);
});

test("injects into documents with no head element", () => {
  const out = injectPwaHead("<html><body>hi</body></html>", { appName: "Solo" });
  assert.match(out, /<head>/);
  assert.match(out, /property="og:title" content="Solo"/);
  assert.match(out, /<\/head>/);
});

test("streaming injector matches </HEAD> case-insensitively", () => {
  const injector = createHeadInjector({ appName: "Wild Race" });
  const chunks = [
    ...injector.push("<html><HEAD><title>x</title></HE"),
    ...injector.push("AD><body>hello</body></html>"),
  ];
  const out = Buffer.concat(chunks).toString("utf8");
  assert.match(out, /property="og:title" content="x"/);
  assert.match(out, /<body>hello<\/body>/);
});

test("is idempotent", () => {
  const once = injectPwaHead("<html><head></head></html>");
  const twice = injectPwaHead(once);
  assert.equal(once, twice);
});

test("uses the app name in the injected title tag", () => {
  const out = injectPwaHead("<html><head></head></html>", { appName: "Wild Race" });
  assert.match(out, /apple-mobile-web-app-title" content="Wild Race"/);
});

test("streaming injector handles </head> split across chunks", () => {
  const injector = createHeadInjector({ appName: "Wild Race" });
  const chunks = [
    ...injector.push("<html><head><title>x</title></he"),
    ...injector.push("ad><body>hello</body></html>"),
  ];
  const out = Buffer.concat(chunks).toString("utf8");
  assert.match(out, /rel="manifest"/);
  assert.ok(out.indexOf("manifest") < out.indexOf("</head>"));
  assert.match(out, /<body>hello<\/body>/);
  assert.deepEqual(injector.flush(), []);
});

test("streaming injector passes post-head chunks through untouched", () => {
  const injector = createHeadInjector();
  injector.push("<html><head></head>");
  const [tail] = injector.push("<body>tail</body>");
  assert.equal(tail.toString("utf8"), "<body>tail</body>");
});

test("streaming injector falls back when no </head> is seen", () => {
  const injector = createHeadInjector();
  assert.deepEqual(injector.push("<html><head>"), []);
  const out = Buffer.concat(injector.flush()).toString("utf8");
  assert.match(out, /rel="manifest"/);
});

test("detects install query", () => {
  assert.equal(isInstallQuery("/?install=1&platform=ios"), true);
  assert.equal(isInstallQuery("/app?foo=1&install=true&platform=ios"), true);
  assert.equal(isInstallQuery("/?install=1"), false);
  assert.equal(isInstallQuery("/?install=1&platform=android"), false);
  assert.equal(isInstallQuery("/?install=0&platform=ios"), false);
  assert.equal(isInstallQuery("/"), false);
});

test("filters non-document paths", () => {
  assert.equal(isDocumentPath("/"), true);
  assert.equal(isDocumentPath("/app"), true);
  assert.equal(isDocumentPath("/api/thing"), false);
  assert.equal(isDocumentPath("/pwa/install/styles.css"), false);
  assert.equal(isDocumentPath("/logo.png"), false);
});

test("strips install params from the app link", () => {
  assert.equal(stripInstallParams("/?install=1&platform=ios"), "/");
  assert.equal(stripInstallParams("/app?install=1&platform=ios&tab=2"), "/app?tab=2");
});

test("uses the workshop name on every deployment hostname", () => {
  assert.equal(appNameFromHost("localhost:8080"), "AgentEats");
  assert.equal(appNameFromHost("172.17.154.217:8080"), "AgentEats");
  assert.equal(appNameFromHost("wild-race.example.test"), "AgentEats");
});

test("rejects hosts that are not plain slugs", () => {
  assert.equal(appNameFromHost("<script>alert(1)</script>"), "AgentEats");
  assert.equal(appNameFromHost('"><img src=x onerror=1>.example.test'), "AgentEats");
});

test("renders install page markup", () => {
  const html = renderInstallPage("wild-race.example.test", "/?install=1&platform=ios");
  assert.match(html, /Add AgentEats to your/);
  assert.match(html, /\/pwa\/install\/styles\.css/);
  assert.match(html, /href="\/"/);
  assert.equal(html.includes("{{APP_NAME}}"), false);
  assert.equal(html.includes("{{APP_URL}}"), false);
});

test("escapes host-derived values in the install page", () => {
  const html = renderInstallPage("<script>alert(1)</script>", "/?install=1&platform=ios");
  assert.equal(html.includes("<script>alert(1)</script>"), false);
});

test("renders the manifest with the per-app name", () => {
  const manifest = JSON.parse(renderWebManifest("wild-race.example.test"));
  assert.equal(manifest.name, "AgentEats");
  assert.equal(manifest.short_name, "AgentEats");
  assert.equal(manifest.icons[0].src, "/pwa/icon-180.png");
});

test("draws the installed app and its icons in the design tokens' colours", () => {
  const styles = readFileSync(join(TEMPLATE_ROOT, "src/styles.css"), "utf8");
  const start = styles.indexOf("@theme {");
  const light = styles.slice(start, styles.indexOf("\n}", start));
  const token = (name, block = light) =>
    block.match(new RegExp(`--color-${name}:\\s*(#[0-9a-f]{6});`, "i"))[1];
  // A mark on black takes the dark appearance's orange, the brand's own #FF6200.
  const darkStart = styles.indexOf(':root[data-theme="dark"] {');
  const dark = styles.slice(darkStart, styles.indexOf("\n}", darkStart));
  const manifest = JSON.parse(renderWebManifest("agenteats.example.test"));
  assert.equal(manifest.background_color.toLowerCase(), token("canvas"));
  // Orange marks actions, never window chrome.
  assert.equal(manifest.theme_color.toLowerCase(), token("canvas"));
  const head = pwaHeadTags().find(([key]) => key === "theme-color")[1];
  assert.match(head, new RegExp(`content="${token("canvas")}"`, "i"));

  const favicon = readFileSync(join(TEMPLATE_ROOT, "public/favicon.svg"), "utf8");
  const fills = [...favicon.matchAll(/fill="(#[0-9a-f]{6})"/gi)].map(([, fill]) =>
    fill.toLowerCase(),
  );
  assert.deepEqual(fills, ["#000000", token("accent", dark)], "an orange mark on black");

  // The raster assets come from tracked sources; scripts/brand/render.mjs redraws them.
  const card = readFileSync(join(TEMPLATE_ROOT, "scripts/brand/og.html"), "utf8");
  assert.match(card, new RegExp(`color: ${token("accent", dark)};`, "i"), "an orange wordmark");
  const render = readFileSync(join(TEMPLATE_ROOT, "scripts/brand/render.mjs"), "utf8");
  assert.match(render, /favicon\.svg/, "the touch icon is drawn from the favicon's A");

  const icon = readFileSync(join(TEMPLATE_ROOT, "public/pwa/icon-180.png"));
  assert.deepEqual([icon.readUInt32BE(16), icon.readUInt32BE(20)], [180, 180]);
  // The share card's size is in its JPEG start-of-frame segment.
  const share = readFileSync(join(TEMPLATE_ROOT, "public/og.jpg"));
  let at = 2;
  while (!(share[at + 1] >= 0xc0 && share[at + 1] <= 0xc2)) at += 2 + share.readUInt16BE(at + 2);
  assert.deepEqual([share.readUInt16BE(at + 7), share.readUInt16BE(at + 5)], [1200, 630]);
});

// Tripwires: the deployed-app path only works if Nitro scans server/ — an
// accidental edit that drops serverDir or the middleware file would otherwise
// fail silently (published apps would just render the app for ?install=1).
test("vite config keeps the nitro serverDir wiring", () => {
  const viteConfig = readFileSync(join(TEMPLATE_ROOT, "vite.config.ts"), "utf8");
  assert.match(viteConfig, /serverDir:\s*"\.\/server"/);
  assert.match(viteConfig, /pwaPlugin\(\)/);
});

test("nitro middleware and its bundled assets exist", () => {
  const middleware = readFileSync(join(TEMPLATE_ROOT, "server/middleware/pwa.ts"), "utf8");
  assert.match(middleware, /install-page\.html\?raw/);
  assert.match(middleware, /virtual:agenteats-og-identity/);
  readFileSync(join(TEMPLATE_ROOT, "scripts/install-page.html"));
  readFileSync(join(TEMPLATE_ROOT, "public/pwa/icon-180.png"));
  readFileSync(join(TEMPLATE_ROOT, "public/pwa/install/styles.css"));
});

test("vite plugin bakes og identity as a virtual module", () => {
  const plugin = readFileSync(join(TEMPLATE_ROOT, "scripts/pwa-plugin.mjs"), "utf8");
  assert.match(plugin, /virtual:agenteats-og-identity/);
  assert.match(plugin, /snapshotOgIdentity/);
});

test("every image the install page names exists, and the page names no other", () => {
  const html = renderInstallPage("agenteats.example.test", "/?install=1");
  const named = [...html.matchAll(/src="(\/pwa\/install\/assets\/[^"]+)"/g)].map((m) => m[1]);
  assert.ok(named.length >= 5, "the page shows its five illustrations");
  for (const path of named) {
    const body = readFileSync(join(TEMPLATE_ROOT, "public", path), "utf8");
    assert.match(body, /^<svg [^>]*xmlns="http:\/\/www\.w3\.org\/2000\/svg"/, `${path} is an SVG`);
  }
});
