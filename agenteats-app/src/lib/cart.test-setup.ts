/* Installed before the cart store is created: zustand's persist middleware
 * attaches its API only when a storage exists at creation time, and Node has no
 * sessionStorage (the bag, per tab). Imported first by cart.test.ts. */
export const memoryStorage = new Map<string, string>();

(globalThis as { sessionStorage?: unknown }).sessionStorage = {
  getItem: (key: string) => memoryStorage.get(key) ?? null,
  setItem: (key: string, value: string) => void memoryStorage.set(key, value),
  removeItem: (key: string) => void memoryStorage.delete(key),
};
