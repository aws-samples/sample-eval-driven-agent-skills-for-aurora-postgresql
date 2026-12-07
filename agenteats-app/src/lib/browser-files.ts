/** The one clipboard and download path every surface shares, so a copy or a saved file behaves
 * the same everywhere and fails the same way when the browser refuses. */

/** Copies text; false when the browser has no clipboard or refuses it. */
export async function copyToClipboard(text: string): Promise<boolean> {
  try {
    if (!navigator.clipboard?.writeText) return false;
    await navigator.clipboard.writeText(text);
    return true;
  } catch {
    return false;
  }
}

/** Saves text as a file the browser downloads, then releases the object URL. */
export function downloadText(name: string, text: string, type = "text/markdown;charset=utf-8") {
  const url = URL.createObjectURL(new Blob([text], { type }));
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = name;
  anchor.click();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}

/** Saves a value as indented JSON. */
export function downloadJson(name: string, value: unknown) {
  downloadText(name, JSON.stringify(value, null, 2), "application/json");
}

/** Saves bytes, such as the testing kit's ZIP, as a file the browser downloads. */
export function downloadBytes(name: string, bytes: Uint8Array<ArrayBuffer>, type: string) {
  const url = URL.createObjectURL(new Blob([bytes], { type }));
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = name;
  anchor.click();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}
