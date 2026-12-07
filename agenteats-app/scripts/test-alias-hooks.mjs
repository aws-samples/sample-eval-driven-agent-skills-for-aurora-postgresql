/* The resolve hook itself. Runs on the loader thread, which is why the repository
 * root is derived from this module's own URL rather than from an environment
 * variable: the hooks thread does not inherit one. */
import { existsSync, readFileSync } from "node:fs";
import { fileURLToPath, pathToFileURL } from "node:url";
import ts from "typescript";

const SRC = fileURLToPath(new URL("../src/", import.meta.url));
const CANDIDATES = ["", ".ts", ".tsx", "/index.ts", "/index.tsx"];

function firstFile(base) {
  for (const suffix of CANDIDATES) {
    const path = base + suffix;
    if (path.endsWith("/")) continue;
    if (existsSync(path)) return path;
  }
  return null;
}

export function resolve(specifier, context, next) {
  let base = null;
  if (specifier.startsWith("@/")) base = SRC + specifier.slice(2);
  else if (specifier.startsWith(".") && context.parentURL?.startsWith("file:")) {
    const parent = fileURLToPath(context.parentURL);
    if (parent.startsWith(SRC)) {
      base = fileURLToPath(new URL(specifier, context.parentURL));
    }
  }
  if (base) {
    const hit = firstFile(base);
    // `module-typescript` is what type stripping needs; without it a .ts file
    // resolved this way is handed to the plain-JS parser.
    if (hit) {
      if (!/\.tsx?$/.test(hit)) return next(pathToFileURL(hit).href, context);
      // A .tsx file holds JSX, which type stripping cannot read: `load` below compiles it.
      const format = hit.endsWith(".tsx") ? "module" : "module-typescript";
      return { url: pathToFileURL(hit).href, shortCircuit: true, format };
    }
  }
  return next(specifier, context);
}

/** Compiles a component file so a test can render it with `react-dom/server`. Only the JSX is
 * transformed; types are erased and nothing is type checked here (`npm run typecheck` does that). */
export async function load(url, context, next) {
  if (!url.startsWith("file:") || !url.endsWith(".tsx")) return next(url, context);
  const source = readFileSync(fileURLToPath(url), "utf8");
  const { outputText } = ts.transpileModule(source, {
    fileName: fileURLToPath(url),
    compilerOptions: {
      jsx: ts.JsxEmit.ReactJSX,
      module: ts.ModuleKind.ESNext,
      target: ts.ScriptTarget.ES2022,
    },
  });
  return { format: "module", source: outputText, shortCircuit: true };
}
