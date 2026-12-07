/* MapLibre 6 resolves its worker as a sibling module relative to
 * `import.meta.url`. Vite pre-bundles `maplibre-gl` into `.vite/deps`, where that
 * sibling does not exist — so the worker never starts, no tile is ever parsed,
 * and the map paints its background colour and nothing else. No error is raised,
 * which is what makes the failure worth a comment: a blank cream rectangle looks
 * like a styling mistake rather than a dead worker.
 *
 * Copying the worker and its one relative import out of the installed
 * maplibre-gl, and pinning `setWorkerUrl` to it, keeps the two from skewing.
 */

import { copyFileSync, mkdirSync } from "node:fs";
import { createRequire } from "node:module";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const require = createRequire(import.meta.url);
const publicDir = join(dirname(fileURLToPath(import.meta.url)), "..", "public");
mkdirSync(publicDir, { recursive: true });

for (const file of ["maplibre-gl-worker.mjs", "maplibre-gl-shared.mjs"]) {
  copyFileSync(require.resolve(`maplibre-gl/dist/${file}`), join(publicDir, file));
}
