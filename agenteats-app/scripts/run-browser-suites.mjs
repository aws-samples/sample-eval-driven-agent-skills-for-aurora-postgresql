// Runs every browser suite against the production build, a few at a time, on a free loopback port.
//   export NITRO_PRESET=node-server; npm run build; npm run test:browser
//   npm run test:browser -- walk chat     only those suites
// AGENTEATS_BROWSER_JOBS sets how many run at once (default 4). Each suite fakes its own host, so
// they share nothing but the server. A failing job prints its whole output; nothing is retried.
import { spawn } from "node:child_process";
import { once } from "node:events";
import { existsSync, readFileSync } from "node:fs";
import { createServer } from "node:net";
import { browserJobs } from "./browser-suites.mjs";

const SERVER = ".output/server/index.mjs";
const DEFAULT_JOBS = 4;

async function freePort() {
  const probe = createServer().listen(0, "127.0.0.1");
  await once(probe, "listening");
  const { port } = probe.address();
  probe.close();
  await once(probe, "close");
  return port;
}

async function ready(url, server) {
  for (let attempt = 0; attempt < 60; attempt += 1) {
    if (server.exitCode !== null) throw new Error(`The app server exited (${server.exitCode}).`);
    const answered = await fetch(`${url}/lab`).then(
      (response) => response.ok,
      () => false,
    );
    if (answered) return;
    await new Promise((resolve) => setTimeout(resolve, 500));
  }
  throw new Error("The app server did not answer /lab within 30 seconds.");
}

/** Run one job and resolve to whether it passed. The script is package.json's own, run by node. */
async function runJob({ suite, part }, url) {
  const command = scripts[`test:e2e:${suite}`].split(" ");
  const started = performance.now();
  const child = spawn(process.execPath, command.slice(1), {
    env: { ...process.env, AGENTEATS_UI_TEST_URL: url, AGENTEATS_UI_PART: part },
    stdio: ["ignore", "pipe", "pipe"],
  });
  const output = [];
  child.stdout.on("data", (chunk) => output.push(chunk));
  child.stderr.on("data", (chunk) => output.push(chunk));
  const [code] = await once(child, "close");
  const seconds = Math.round((performance.now() - started) / 1000);
  console.log(`${code === 0 ? "ok  " : "FAIL"} ${String(seconds).padStart(4)}s  ${suite} ${part}`);
  if (code !== 0) console.log(Buffer.concat(output).toString());
  return code === 0;
}

const scripts = JSON.parse(readFileSync("package.json", "utf8")).scripts;
const atOnce = Number(process.env.AGENTEATS_BROWSER_JOBS || DEFAULT_JOBS);
if (!Number.isInteger(atOnce) || atOnce < 1)
  throw new Error("AGENTEATS_BROWSER_JOBS must be 1 or more.");
if (!existsSync(SERVER))
  throw new Error(`No ${SERVER}: export NITRO_PRESET=node-server, then npm run build.`);
const chosen = process.argv.slice(2);
const queue = browserJobs(chosen.length ? [...new Set(chosen)] : undefined);
const port = await freePort();
const url = `http://127.0.0.1:${port}`;
const server = spawn(process.execPath, [SERVER], {
  env: {
    ...process.env,
    HOST: "127.0.0.1",
    PORT: String(port),
    WORKSHOP_ISOLATED_PARTICIPANT_DEPLOYMENT: "1",
  },
  stdio: "ignore",
});
const failed = [];
const started = performance.now();
try {
  await ready(url, server);
  const total = queue.length;
  const worker = async () => {
    for (let job = queue.shift(); job; job = queue.shift())
      if (!(await runJob(job, url))) failed.push(`${job.suite} ${job.part}`);
  };
  await Promise.all(Array.from({ length: atOnce }, worker));
  const seconds = Math.round((performance.now() - started) / 1000);
  console.log(`${total - failed.length} of ${total} browser jobs passed in ${seconds}s`);
  if (failed.length) console.log(`FAILED: ${failed.join(", ")}`);
} finally {
  server.kill();
}
process.exitCode = failed.length ? 1 : 0;
