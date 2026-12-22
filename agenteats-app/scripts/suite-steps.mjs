// Runs a browser suite's steps in order, or one part of them, so CI can share a long suite between
// jobs. A step is one top-level check that opens its own browser context and leaves nothing for
// the next one. `AGENTEATS_UI_PART=2/3` runs the second of three parts; without it, all run.
import assert from "node:assert/strict";

/** Read `2/3` as `{ part: 2, of: 3 }`; nothing means the whole suite. */
export function readPart(value) {
  if (!value) return { part: 1, of: 1 };
  const match = /^([1-9]\d*)\/([1-9]\d*)$/.exec(value);
  assert.ok(match, `AGENTEATS_UI_PART must look like 2/3, not ${value}`);
  const [part, of] = [Number(match[1]), Number(match[2])];
  assert.ok(part <= of, `AGENTEATS_UI_PART names part ${part} of only ${of}`);
  return { part, of };
}

/** Deal every step to one part, heaviest first to the lightest part, keeping the suite's order
 * inside a part. `seconds` is a rough time: it moves work between parts and never drops a step. */
export function dealSteps(steps, of) {
  const parts = Array.from({ length: of }, () => ({ seconds: 0, steps: [] }));
  const order = steps.map((step, index) => ({ step, index }));
  order.sort((a, b) => (b.step.seconds ?? 1) - (a.step.seconds ?? 1) || a.index - b.index);
  for (const item of order) {
    const lightest = parts.reduce((least, part) => (part.seconds < least.seconds ? part : least));
    lightest.steps.push(item);
    lightest.seconds += item.step.seconds ?? 1;
  }
  return parts.map((part) => part.steps.sort((a, b) => a.index - b.index).map((item) => item.step));
}

/** Name a step after what it checks. */
export const suiteStep = (name, run, seconds = 1) => ({ name, run, seconds });

/** Run this process's part and print each step's time. Returns the line a suite ends on when it ran
 * only a part, or null after the whole suite, whose own closing line then holds. */
export async function runSteps(steps, value = process.env.AGENTEATS_UI_PART) {
  const { part, of } = readPart(value);
  assert.equal(new Set(steps.map((item) => item.name)).size, steps.length, "step names repeat");
  assert.ok(of <= steps.length, `${steps.length} steps cannot fill ${of} parts`);
  const mine = dealSteps(steps, of)[part - 1];
  for (const { name, run } of mine) {
    const started = performance.now();
    await run();
    console.log(`step ${((performance.now() - started) / 1000).toFixed(1)}s ${name}`);
  }
  return of === 1 ? null : `PASS: part ${part} of ${of}, ${mine.length} of ${steps.length} steps.`;
}
