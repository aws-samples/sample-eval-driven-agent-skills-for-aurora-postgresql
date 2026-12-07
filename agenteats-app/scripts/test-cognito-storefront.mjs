// Compiled HTTP integration: real app, OIDC verification, relay, backend and PostgreSQL.
// The loopback OIDC provider is a test double. This is NOT live AWS Cognito or browser proof.
import assert from "node:assert/strict";
import { createHash, randomBytes, randomUUID } from "node:crypto";
import { spawn, execFileSync } from "node:child_process";
import { createServer } from "node:http";
import { chmod, mkdir, mkdtemp, writeFile } from "node:fs/promises";
import { createWriteStream } from "node:fs";
import { tmpdir } from "node:os";
import { resolve } from "node:path";
import { exportJWK, generateKeyPair, SignJWT } from "jose";

const root = resolve("..");
const python = process.env.WORKSHOP_TEST_PYTHON || resolve(root, ".venv/bin/python");
assert.equal(
  process.env.AGENTEATS_COGNITO_SQL_TESTS,
  "1",
  "Explicit disposable PostgreSQL opt-in required",
);
assert.equal(process.env.PGHOST, "127.0.0.1", "Only a loopback test database is allowed");
assert.match(process.env.PGDATABASE || "", /^workshop_cognito_ci(?:_[a-z0-9]+)?$/);
const scratch = await mkdtemp(resolve(tmpdir(), "agenteats-cognito-sql-"));
await chmod(scratch, 0o700);
const output = resolve(
  process.env.AGENTEATS_ACCEPTANCE_REPORT || "../.local/cognito-sql/verification.json",
);
const children = [];
const servers = [];
const environment = { ...process.env, AWS_EC2_METADATA_DISABLED: "true" };
for (const key of Object.keys(environment)) {
  if (/^(AWS_|AURORA_|AGENTEATS_|WORKSHOP_|COGNITO_)/.test(key)) delete environment[key];
}
environment.AWS_EC2_METADATA_DISABLED = "true";
environment.AURORA_SQL_BACKEND = "psycopg";
const report = {
  started_at: new Date().toISOString(),
  source_revision: execFileSync("git", ["rev-parse", "HEAD"], {
    cwd: root,
    encoding: "utf8",
  }).trim(),
  scope:
    "Compiled HTTP Cognito-mode route + real backend + PostgreSQL. Local test OIDC provider; not AWS Cognito, Aurora, CloudFront or a browser.",
  auth_mode: "cognito",
  business_response_fixtures: false,
  checks: [],
};

async function listen(server) {
  await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
  servers.push(server);
  return `http://127.0.0.1:${server.address().port}`;
}

async function freePort() {
  const server = createServer();
  await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
  const port = server.address().port;
  await new Promise((resolve) => server.close(resolve));
  return port;
}

function launch(command, args, extra, name, cwd = root) {
  const log = createWriteStream(resolve(scratch, `${name}.log`), { mode: 0o600 });
  const child = spawn(command, args, {
    cwd,
    env: { ...environment, ...extra },
    stdio: ["ignore", "pipe", "pipe"],
  });
  child.stdout.pipe(log);
  child.stderr.pipe(log);
  children.push(child);
  return child;
}

async function ready(url, child) {
  const deadline = Date.now() + 60000;
  while (Date.now() < deadline) {
    assert.equal(child.exitCode, null, "Owned server exited before readiness");
    try {
      const response = await fetch(url, { redirect: "manual", signal: AbortSignal.timeout(1000) });
      if (response.status < 500) return;
    } catch {
      /* Starting; the bounded deadline is the readiness gate. */
    }
    await new Promise((resolve) => setTimeout(resolve, 250));
  }
  throw new Error("Owned server did not become ready");
}

async function bodyText(request) {
  const chunks = [];
  for await (const chunk of request) chunks.push(chunk);
  return Buffer.concat(chunks).toString();
}

function cookie(response, name) {
  const header = response.headers.getSetCookie().find((value) => value.startsWith(`${name}=`));
  assert.ok(header, `Expected ${name} cookie`);
  assert.match(header, /; HttpOnly/);
  assert.match(header, /; Secure/);
  assert.match(header, /; SameSite=Lax/);
  return header.split(";", 1)[0];
}

try {
  const { privateKey, publicKey } = await generateKeyPair("RS256", { extractable: true });
  const jwk = { ...(await exportJWK(publicKey)), kid: "ci-only", alg: "RS256", use: "sig" };
  const clientId = "ci-client";
  const clientSecret = randomBytes(32).toString("hex");
  const codes = new Map();
  let issuer;
  const provider = createServer(async (request, response) => {
    try {
      const url = new URL(request.url, issuer);
      if (url.pathname === "/.well-known/openid-configuration") {
        response.setHeader("Content-Type", "application/json");
        response.end(
          JSON.stringify({
            issuer,
            authorization_endpoint: `${issuer}/authorize`,
            token_endpoint: `${issuer}/token`,
            jwks_uri: `${issuer}/keys`,
          }),
        );
      } else if (url.pathname === "/keys") {
        response.setHeader("Content-Type", "application/json");
        response.end(JSON.stringify({ keys: [jwk] }));
      } else if (url.pathname === "/authorize") {
        assert.equal(url.searchParams.get("client_id"), clientId);
        assert.equal(url.searchParams.get("code_challenge_method"), "S256");
        const code = randomUUID();
        codes.set(code, Object.fromEntries(url.searchParams));
        const callback = new URL(url.searchParams.get("redirect_uri"));
        callback.searchParams.set("code", code);
        callback.searchParams.set("state", url.searchParams.get("state"));
        response.writeHead(302, { Location: callback.toString() }).end();
      } else if (url.pathname === "/token") {
        assert.equal(
          request.headers.authorization,
          `Basic ${Buffer.from(`${clientId}:${clientSecret}`).toString("base64")}`,
        );
        const params = new URLSearchParams(await bodyText(request));
        const login = codes.get(params.get("code"));
        assert.ok(login, "Unknown or reused authorization code");
        codes.delete(params.get("code"));
        assert.equal(params.get("redirect_uri"), login.redirect_uri);
        assert.equal(
          createHash("sha256").update(params.get("code_verifier")).digest("base64url"),
          login.code_challenge,
        );
        const token = await new SignJWT({
          nonce: login.nonce,
          token_use: "id",
          "cognito:username": login.login_hint,
        })
          .setProtectedHeader({ alg: "RS256", kid: "ci-only" })
          .setIssuer(issuer)
          .setAudience(clientId)
          .setSubject(login.login_hint)
          .setIssuedAt()
          .setExpirationTime("5m")
          .sign(privateKey);
        response.setHeader("Content-Type", "application/json");
        response.end(JSON.stringify({ id_token: token }));
      } else response.writeHead(404).end();
    } catch {
      response.writeHead(400).end("Test provider rejected request");
    }
  });
  issuer = await listen(provider);

  execFileSync(
    python,
    [
      "-m",
      "aurora_pg_scenarios.agenteats",
      "provision",
      "--profile",
      "dev",
      "--expected-target",
      `127.0.0.1:${environment.PGPORT || "5432"}/${environment.PGDATABASE}`,
    ],
    { cwd: root, env: environment, stdio: ["ignore", "ignore", "pipe"] },
  );
  const backendPort = await freePort();
  const backendUrl = `http://127.0.0.1:${backendPort}`;
  const apiKey = randomBytes(32).toString("hex");
  const backend = launch(
    python,
    ["-m", "workshop_backend.app"],
    { WORKSHOP_PORT: String(backendPort), WORKSHOP_API_KEY: apiKey },
    "backend",
  );
  await ready(`${backendUrl}/health`, backend);
  const appPort = await freePort();
  const base = `http://127.0.0.1:${appPort}`;
  const app = launch(
    process.execPath,
    [resolve(".output/server/index.mjs")],
    {
      PORT: String(appPort),
      HOST: "127.0.0.1",
      WORKSHOP_BACKEND_URL: backendUrl,
      WORKSHOP_API_KEY: apiKey,
      WORKSHOP_AUTH_REQUIRED: "1",
      WORKSHOP_ISOLATED_PARTICIPANT_DEPLOYMENT: "0",
      COGNITO_ISSUER: issuer,
      COGNITO_CLIENT_ID: clientId,
      COGNITO_CLIENT_SECRET: clientSecret,
      AGENTEATS_PUBLIC_URL: base,
      AGENTEATS_AUTH_SECRET: randomBytes(48).toString("hex"),
    },
    "compiled-app",
    resolve(root, "agenteats-app"),
  );
  await ready(`${base}/api/workshop/storefront/orders/latest`, app);

  async function signIn(subject) {
    const start = await fetch(`${base}/login`, { redirect: "manual" });
    assert.equal(start.status, 302);
    const loginCookie = cookie(start, "__Host-agenteats-login");
    const authorize = new URL(start.headers.get("location"));
    authorize.searchParams.set("login_hint", subject); // Test provider only, not an app identity override.
    const authorized = await fetch(authorize, { redirect: "manual" });
    assert.equal(authorized.status, 302);
    const finish = await fetch(authorized.headers.get("location"), {
      redirect: "manual",
      headers: { Cookie: loginCookie },
    });
    assert.equal(finish.status, 302, "Compiled callback must accept the signed provider token");
    return cookie(finish, "__Host-agenteats-session");
  }
  async function request(path, session, { method = "GET", payload, headers = {} } = {}) {
    return fetch(`${base}${path}`, {
      method,
      redirect: "manual",
      headers: {
        Cookie: session || "",
        Origin: base,
        ...(payload ? { "Content-Type": "application/json" } : {}),
        ...headers,
      },
      body: payload ? JSON.stringify(payload) : undefined,
    });
  }
  const alice = await signIn("participant-alice");
  const bob = await signIn("participant-bob");
  report.checks.push(
    "Two subjects completed the compiled OIDC callback with signature, nonce and PKCE verification",
  );
  const route = "/api/workshop/storefront";
  const attempt = randomUUID();
  const order = {
    request_id: attempt,
    lines: [{ dish_id: "smash-stack", qty: 1 }],
    address: "CI synthetic delivery",
    promo_code: " gameday40 ",
    lead_dish_id: "smash-stack",
  };
  let committed;
  let dropError = null;
  const drop = await listen(
    createServer(async (incoming, outgoing) => {
      try {
        const response = await request(`${route}/checkout`, alice, {
          method: "POST",
          payload: JSON.parse(await bodyText(incoming)),
        });
        assert.equal(response.status, 200);
        committed = await response.json();
        assert.equal(committed.succeeded, true);
        outgoing.destroy(); // Drop only after the real backend committed and responded.
      } catch (error) {
        dropError = error;
        outgoing.writeHead(502).end("Real checkout did not commit");
      }
    }),
  );
  let dropped = false;
  try {
    await fetch(drop, { method: "POST", body: JSON.stringify(order) });
  } catch {
    dropped = true;
  }
  if (dropError) throw dropError;
  assert.equal(dropped, true, "The committed response must actually be lost");
  assert.ok(committed?.succeeded, "A lost response is meaningful only after a real commit");
  const retry = await request(`${route}/checkout`, alice, { method: "POST", payload: order });
  assert.equal(retry.status, 200);
  assert.deepEqual(await retry.json(), committed);
  report.order_reference = committed.order_reference;
  const rowCount = execFileSync(
    python,
    [
      "-c",
      "import psycopg,sys; c=psycopg.connect(); print(c.execute('SELECT count(*) FROM agenteats.storefront_orders WHERE request_id=%s',(sys.argv[1],)).fetchone()[0])",
      attempt,
    ],
    { env: environment, encoding: "utf8" },
  ).trim();
  assert.equal(rowCount, "1");
  report.checks.push(
    "Response loss after commit and retry returned the identical receipt; independent SQL found exactly one row",
  );
  const tracking = `${route}/orders/${committed.order_reference}/tracker`;
  const own = await request(tracking, alice);
  assert.equal(own.status, 200);
  const receipt = (await own.json()).order;
  assert.equal(receipt.total, 8.4);
  assert.equal(receipt.promo_code, "GAMEDAY40");
  assert.equal((await request(tracking, bob)).status, 404);
  // Bob has no order: the relay's not-yet answer, 200 for the browser with 404 in its header.
  const latest = await request(`${route}/orders/latest`, bob);
  assert.equal(latest.status, 200);
  assert.equal(latest.headers.get("x-workshop-status"), "404");
  assert.equal((await latest.json()).order, undefined);
  assert.equal(
    (
      await request(tracking, bob, {
        headers: { "X-Workshop-Client-ID": "auth:participant-alice" },
      })
    ).status,
    404,
  );
  assert.equal((await request(tracking, "")).status, 401);
  const signature = alice.lastIndexOf(".") + 1;
  const tampered =
    alice.slice(0, signature) + (alice[signature] === "A" ? "B" : "A") + alice.slice(signature + 1);
  assert.equal((await request(tracking, tampered)).status, 401);
  const aliceAgain = await signIn("participant-alice");
  assert.equal((await request(tracking, aliceAgain)).status, 200);
  assert.equal(
    (
      await request(`${route}/checkout`, bob, {
        method: "POST",
        payload: order,
        headers: { Origin: "https://unrelated.example", "Sec-Fetch-Site": "cross-site" },
      })
    ).status,
    403,
  );
  report.checks.push(
    "Distinct subjects are isolated, forged identity and session cookies fail, and the same subject retains its receipt across sign-ins",
  );
  report.checks.push("Cross-site checkout is refused");
  const range = await request("/api/map-archive", alice, { headers: { Range: "bytes=0-126" } });
  assert.equal(range.status, 206);
  assert.match(range.headers.get("content-range"), /^bytes 0-126\/\d+$/);
  assert.equal(range.headers.get("content-encoding"), null);
  assert.equal((await range.arrayBuffer()).byteLength, 127);
  assert.equal(
    (await request("/api/map-archive", "", { headers: { Range: "bytes=0-126" } })).status,
    401,
  );
  report.checks.push(
    "Authenticated map ranges return uncompressed 206 bytes; anonymous map access is refused",
  );
  report.status = "PASS";
} catch (error) {
  report.status = "FAIL";
  report.error = error.message;
  process.exitCode = 1;
} finally {
  for (const server of servers) {
    server.closeAllConnections();
    server.close();
  }
  for (const child of children) {
    child.kill("SIGTERM");
    await Promise.race([
      new Promise((resolve) => child.once("exit", resolve)),
      new Promise((resolve) => setTimeout(resolve, 3000)),
    ]);
    if (child.exitCode === null) child.kill("SIGKILL");
  }
  report.finished_at = new Date().toISOString();
  await mkdir(resolve(output, ".."), { recursive: true });
  await writeFile(output, JSON.stringify(report, null, 2) + "\n");
  console.log(JSON.stringify(report, null, 2));
}
