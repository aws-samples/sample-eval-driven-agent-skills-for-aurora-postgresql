export const LAPTOP_VIEWPORT = { width: 1280, height: 720 };

export async function goto(page, url) {
  for (let attempt = 0; attempt < 3; attempt += 1) {
    try {
      return await page.goto(url, { waitUntil: "domcontentloaded" });
    } catch (error) {
      if (attempt === 2 || !/ERR_ABORTED/.test(String(error))) throw error;
    }
  }
}

export async function settle(page) {
  await page.waitForLoadState("networkidle", { timeout: 15_000 }).catch(() => {});
  await page.waitForFunction(
    () =>
      ![...document.querySelectorAll("[data-primary-control] button")].some((el) =>
        /Checking active/.test(el.textContent),
      ),
    null,
    { timeout: 25_000 },
  );
}

export async function fullyVisible(page, locator) {
  const box = await locator.boundingBox();
  const viewport = page.viewportSize();
  if (!box || !viewport) return { ok: false, detail: "control not found" };
  if (
    box.x < 0 ||
    box.y < 0 ||
    box.x + box.width > viewport.width ||
    box.y + box.height > viewport.height
  ) {
    return {
      ok: false,
      detail: "box " + Math.round(box.y) + ".." + Math.round(box.y + box.height) + " px",
    };
  }
  // Require the actual control, or its own descendant, to receive the hit.
  // Checking only its wrapper also accepts a sibling covering the button.
  const covered = await locator.evaluate((element, rect) => {
    const inset = Math.min(9, rect.height / 4, rect.width / 4);
    const points = [
      [rect.x + inset, rect.y + inset],
      [rect.x + rect.width - inset, rect.y + inset],
      [rect.x + inset, rect.y + rect.height - inset],
      [rect.x + rect.width - inset, rect.y + rect.height - inset],
      [rect.x + rect.width / 2, rect.y + rect.height / 2],
    ];
    return points.filter(([x, y]) => {
      const target = document.elementFromPoint(x, y);
      return !target || (target !== element && !element.contains(target));
    }).length;
  }, box);
  return {
    ok: covered === 0,
    detail: covered
      ? covered + " of 5 points obscured"
      : "fully visible at " + Math.round(box.y) + " px",
  };
}
