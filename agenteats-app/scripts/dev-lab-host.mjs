// A local Incident Lab: the Vite dev server with a fake host for each of the three labs answering
// the relay. Nothing here is a live run, an agent or Aurora; every answer is a labelled fixture.
// Start incident runs 40 seconds while its record moves stage by stage, a comparison finishes
// 45 seconds after it starts, Prove loads the report the workshop's own `submit` writes over
// each lab's solution, and Export downloads the kit the workshop's own `loop export` builds
// there, all in a scratch workspace removed on exit.
import http from "node:http";
import { spawn } from "node:child_process";
import { mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { labHosts, solutionKits, solutionReports } from "./fake-lab-relay.mjs";

const VITE_PORT = Number(process.env.DEV_LAB_VITE_PORT || 3000);
const PORT = Number(process.env.DEV_LAB_PORT || 3100);
const workspace = mkdtempSync(join(tmpdir(), "dev-lab-"));

const vite = spawn("npx", ["vite", "dev", "--host", "127.0.0.1", "--port", String(VITE_PORT)], {
  stdio: "inherit",
  env: { ...process.env, WORKSHOP_ISOLATED_PARTICIPANT_DEPLOYMENT: "1", WORKSHOP_DEV_LAB: "1" },
});
process.on("exit", () => {
  vite.kill();
  rmSync(workspace, { recursive: true, force: true });
});
for (const signal of ["SIGINT", "SIGTERM"]) process.on(signal, () => process.exit(0));

const reports = solutionReports(workspace);
const kits = solutionKits(workspace);
const { route } = labHosts(
  {
    comparison: true,
    receipt: true,
    finishAfterMs: 45_000,
    gradedAfterMs: 20_000,
    startAfterMs: 40_000,
    // The customer chat is off unless asked for, as on a real host: WORKSHOP_CUSTOMER_CHAT=1.
    customerChat: process.env.WORKSHOP_CUSTOMER_CHAT === "1",
  },
  reports,
  kits,
);

function body(request) {
  return new Promise((resolve) => {
    const chunks = [];
    request.on("data", (chunk) => chunks.push(chunk));
    request.on("end", () => resolve(Buffer.concat(chunks).toString()));
  });
}

async function fake(request, response) {
  const text = await body(request);
  const adapter = {
    request: () => ({
      url: () => `http://127.0.0.1${request.url}`,
      method: () => request.method,
      postDataJSON: () => (text ? JSON.parse(text) : null),
    }),
    // Headers too: a record that does not exist yet travels as 200 with `x-workshop-status: 404`,
    // as the real relay sends it.
    fulfill: ({ status, json, headers = {} }) => {
      response.writeHead(status, { "content-type": "application/json", ...headers });
      response.end(JSON.stringify(json));
    },
  };
  await route(adapter);
}

function proxy(request, response) {
  const upstream = http.request(
    {
      host: "127.0.0.1",
      port: VITE_PORT,
      path: request.url,
      method: request.method,
      headers: request.headers,
    },
    (answer) => {
      response.writeHead(answer.statusCode ?? 502, answer.headers);
      answer.pipe(response);
    },
  );
  upstream.on("error", () => {
    response.writeHead(502);
    response.end("The dev server is starting; reload in a moment.");
  });
  request.pipe(upstream);
}

http
  .createServer((request, response) =>
    request.url?.startsWith("/api/workshop/")
      ? void fake(request, response)
      : proxy(request, response),
  )
  .listen(PORT, "127.0.0.1", () =>
    console.log(
      `Incident Lab on http://127.0.0.1:${PORT}/lab/midweek (also /lab/friday and /lab/superbowl)`,
    ),
  );
