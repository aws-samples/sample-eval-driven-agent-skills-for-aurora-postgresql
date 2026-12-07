import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { beforeEach, describe, it } from "node:test";

import { memoryStorage } from "./cart.test-setup.ts";
import { cartSubtotal, cartTotal, useCart } from "./cart.ts";
import { discountFor } from "./promos.ts";
import { DEFAULT_DELIVERY_AREA } from "./menu.ts";
import type { StorefrontOrder } from "./workshop/storefront-live.ts";
import { labForOrder, PREPARED_ORDERS, type PreparedOrderLab } from "./prepared-orders.ts";

const ORDER: StorefrontOrder = {
  id: "AE-000001",
  placed_at: "2026-08-31T12:00:00Z",
  address: "Lower East Side",
  promo_code: null,
  lead_dish_id: "wings-40",
  lines: [{ dish_id: "wings-40", qty: 1, unit_price: 58, line_total: 58 }],
  subtotal: 58,
  discount: 0,
  total: 58,
};

describe("checkout attempt identity", () => {
  it("retains one key across retry and reload, and replaces it for a changed bag", async () => {
    useCart.setState({ checkoutAttempt: null });
    const first = useCart.getState().checkoutRequestId("bag-one");
    assert.equal(useCart.getState().checkoutRequestId("bag-one"), first);
    await useCart.persist.rehydrate();
    assert.equal(useCart.getState().checkoutRequestId("bag-one"), first);
    assert.notEqual(useCart.getState().checkoutRequestId("bag-two"), first);
    useCart.getState().recordOrder(ORDER);
    assert.equal(useCart.getState().checkoutAttempt, null);
    const next = useCart.getState().checkoutRequestId("bag-one");
    assert.notEqual(next, first);
    useCart.getState().startNewOrder();
    assert.notEqual(useCart.getState().checkoutRequestId("bag-one"), next);
  });
});

describe("applied promotion consistency", () => {
  it("prices a mixed bag from its applied code and retains it across quantity changes and reloads", async () => {
    useCart.setState({ lines: [], promo: null, promoError: null });
    useCart.getState().add("smash-stack", 2);
    useCart.getState().add("wings-40");
    assert.equal(cartSubtotal(useCart.getState().lines), 86);
    assert.equal(discountFor(useCart.getState().lines, null), 0);
    assert.equal(useCart.getState().applyPromo(" gameday40 "), true);
    assert.equal(cartTotal(useCart.getState().lines, useCart.getState().promo), 51.6);
    useCart.getState().setQty("smash-stack", 3);
    assert.equal(cartTotal(useCart.getState().lines, useCart.getState().promo), 60);
    await useCart.persist.rehydrate();
    assert.equal(useCart.getState().promo, "GAMEDAY40");
    assert.equal(cartTotal(useCart.getState().lines, useCart.getState().promo), 60);
    useCart.getState().clearPromo();
    assert.equal(cartTotal(useCart.getState().lines, useCart.getState().promo), 100);
    useCart.setState({ lines: [], promo: null, promoError: null });
  });

  it("keeps an applied offer when a replacement is invalid", () => {
    useCart.getState().applyPromo("GAMEDAY40");
    assert.equal(useCart.getState().applyPromo("TYPO"), false);
    assert.equal(useCart.getState().promo, "GAMEDAY40");
    assert.match(useCart.getState().promoError!, /unchanged/);
    useCart.getState().clearPromo();
    assert.equal(useCart.getState().promoError, null);
  });
});

describe("bag persistence", () => {
  it("starts a fresh bag while preserving the backend order, including after rehydration", async () => {
    useCart.getState().recordOrder(ORDER);
    useCart.getState().add("wings-40", 2);
    useCart.getState().applyPromo("GAMEDAY40");
    useCart.getState().startNewOrder();
    assert.deepEqual(useCart.getState().lines, []);
    assert.equal(useCart.getState().promo, null);
    assert.equal(useCart.getState().newOrderDraft, true);
    assert.equal(useCart.getState().order, ORDER);
    const persisted = memoryStorage.get("agenteats-bag")!;
    useCart.setState({ newOrderDraft: false });
    memoryStorage.set("agenteats-bag", persisted);
    await useCart.persist.rehydrate();
    useCart.getState().setOrder(ORDER);
    assert.equal(
      useCart.getState().newOrderDraft,
      true,
      "reading history cannot reopen a finished order",
    );
    assert.equal(useCart.getState().order, ORDER);
    assert.equal(JSON.parse(memoryStorage.get("agenteats-bag")!).state.order, undefined);
    useCart.getState().recordOrder({ ...ORDER, id: "AE-000002" });
    assert.equal(
      useCart.getState().newOrderDraft,
      false,
      "a new confirmed checkout ends draft mode",
    );
  });
  it("keeps the bag across a reload and drops it once an order is recorded", async () => {
    useCart.setState({ lines: [], order: null, promo: null });
    useCart.getState().add("wings-40", 2);
    await new Promise((resolve) => setTimeout(resolve, 0));
    const saved = JSON.parse(memoryStorage.get("agenteats-bag") ?? "{}") as {
      state?: { lines?: unknown[] };
    };
    assert.deepEqual(saved.state?.lines, [{ dishId: "wings-40", qty: 2 }]);

    await useCart.persist.rehydrate();
    assert.deepEqual(useCart.getState().lines, [{ dishId: "wings-40", qty: 2 }]);

    useCart.getState().recordOrder(ORDER);
    await new Promise((resolve) => setTimeout(resolve, 0));
    const cleared = JSON.parse(memoryStorage.get("agenteats-bag") ?? "{}") as {
      state?: { lines?: unknown[] };
    };
    assert.deepEqual(cleared.state?.lines, []);
  });
});

describe("backend-owned cart completion", () => {
  it("starts with the selected delivery area and no order", () => {
    useCart.setState({ order: null, orderHydration: { state: "loading" } });
    assert.equal(useCart.getState().address, DEFAULT_DELIVERY_AREA);
    assert.equal(useCart.getState().order, null);
    assert.deepEqual(useCart.getState().orderHydration, { state: "loading" });
  });

  it("clears the bag only when a persisted order is recorded", () => {
    useCart.setState({ lines: [{ dishId: "wings-40", qty: 1 }], promo: null, order: null });
    useCart.getState().recordOrder(ORDER);
    assert.deepEqual(useCart.getState().lines, []);
    assert.equal(useCart.getState().order?.id, "AE-000001");
    assert.deepEqual(useCart.getState().orderHydration, { state: "available" });
  });

  it("keeps empty and unavailable latest-order hydration distinct", () => {
    useCart.setState({ order: null, orderHydration: { state: "loading" } });
    useCart.getState().setOrderHydration({
      state: "unavailable",
      reason: "The workshop service could not be reached.",
    });
    assert.deepEqual(useCart.getState().orderHydration, {
      state: "unavailable",
      reason: "The workshop service could not be reached.",
    });
    useCart.getState().setOrderHydration({ state: "empty" });
    assert.deepEqual(useCart.getState().orderHydration, { state: "empty" });
  });

  it("contains no browser-generated order implementation", async () => {
    const source = await readFile(new URL("./cart.ts", import.meta.url), "utf8");
    assert.doesNotMatch(source, /Math\.random/);
    assert.doesNotMatch(source, /\bplace:\s*\(/);
  });
});

describe("prepared order shortcuts", () => {
  beforeEach(() => {
    useCart.setState({
      lines: [],
      address: DEFAULT_DELIVERY_AREA,
      promo: null,
      promoError: null,
      order: null,
      newOrderDraft: false,
      checkoutAttempt: null,
      preparedLab: null,
      orderLabContext: null,
    });
  });

  function confirmedPreparedOrder(lab: PreparedOrderLab): StorefrontOrder {
    const preset = PREPARED_ORDERS[lab];
    return {
      ...ORDER,
      address: preset.area,
      lead_dish_id: preset.dishId,
      lines: [{ dish_id: preset.dishId, qty: 1, unit_price: 18, line_total: 18 }],
    };
  }

  it("fills one bag atomically without placing an order or losing backend order history", () => {
    useCart.getState().setOrder(ORDER);
    let updates = 0;
    const unsubscribe = useCart.subscribe(() => updates++);
    assert.equal(useCart.getState().prepareCart("friday"), "prepared");
    unsubscribe();
    assert.equal(updates, 1);
    assert.deepEqual(useCart.getState().lines, [{ dishId: "wings-8", qty: 1 }]);
    assert.equal(useCart.getState().address, "Bed-Stuy");
    assert.equal(useCart.getState().promo, "GAMEDAY40");
    assert.equal(useCart.getState().preparedLab, "friday");
    assert.equal(useCart.getState().order, ORDER);
    assert.equal(useCart.getState().newOrderDraft, true);
    assert.equal(useCart.getState().orderLabContext, null);
  });

  it("leaves a different bag untouched until Replace bag is selected", () => {
    useCart.getState().add("wings-40", 2);
    useCart.getState().applyPromo("GAMEDAY40");
    const previous = useCart.getState();
    assert.equal(previous.prepareCart("midweek"), "confirmation-required");
    assert.equal(useCart.getState(), previous);
    assert.equal(previous.prepareCart("midweek", { replace: true }), "prepared");
    assert.deepEqual(useCart.getState().lines, [{ dishId: "spinach-chive-dumplings", qty: 1 }]);
    assert.equal(useCart.getState().promo, "GAMEDAY40");
  });

  it("arrives discounted by the existing promo logic and lets the participant remove the code", () => {
    useCart.getState().prepareCart("midweek");
    const { lines, promo } = useCart.getState();
    assert.equal(cartTotal(lines, promo), Math.round(cartSubtotal(lines) * 0.6 * 100) / 100);
    useCart.getState().clearPromo();
    assert.equal(useCart.getState().promo, null);
    assert.equal(cartTotal(lines, null), cartSubtotal(lines));
  });

  it("applies the code only for the prepared order, never to ordinary shopping", () => {
    useCart.getState().add("wings-8");
    assert.equal(useCart.getState().promo, null);
    useCart.getState().prepareCart("friday");
    useCart.getState().startNewOrder();
    useCart.getState().add("wings-8");
    assert.equal(useCart.getState().promo, null);
  });

  it("preserves the retry identity for the same prepared bag, including reload", async () => {
    useCart.getState().prepareCart("superbowl");
    const retry = useCart.getState().checkoutRequestId("exact-alex-bag");
    useCart.getState().prepareCart("superbowl");
    assert.equal(useCart.getState().checkoutAttempt?.key, retry);
    await useCart.persist.rehydrate();
    assert.equal(useCart.getState().preparedLab, "superbowl");
    useCart.getState().prepareCart("superbowl");
    assert.equal(useCart.getState().checkoutRequestId("exact-alex-bag"), retry);
    useCart.getState().prepareCart("midweek", { replace: true });
    assert.equal(useCart.getState().checkoutAttempt, null);
  });

  it("gives a generic bag that gains the promotion a new key, since it is a different order", () => {
    useCart.getState().add("wings-8");
    useCart.getState().setAddress("Bed-Stuy");
    const retry = useCart.getState().checkoutRequestId("generic-friday-bag");
    useCart.getState().prepareCart("friday");
    assert.equal(useCart.getState().promo, "GAMEDAY40");
    assert.equal(useCart.getState().checkoutAttempt, null);
    assert.notEqual(useCart.getState().checkoutRequestId("generic-friday-bag"), retry);
  });

  it("attaches Friday navigation to an identical generic retry without creating another order key", async () => {
    useCart.getState().add("wings-8");
    useCart.getState().setAddress("Bed-Stuy");
    useCart.getState().applyPromo("GAMEDAY40");
    const retry = useCart.getState().checkoutRequestId("generic-friday-bag");
    assert.equal(useCart.getState().checkoutAttempt?.lab, null);

    assert.equal(useCart.getState().prepareCart("friday"), "prepared");
    assert.equal(useCart.getState().checkoutAttempt?.key, retry);
    assert.equal(useCart.getState().checkoutAttempt?.lab, "friday");
    useCart.getState().prepareCart("friday");
    await useCart.persist.rehydrate();
    assert.equal(useCart.getState().checkoutRequestId("generic-friday-bag"), retry);

    useCart.getState().recordOrder(confirmedPreparedOrder("friday"), retry);
    assert.equal(labForOrder(useCart.getState().orderLabContext, ORDER.id), "friday");
  });

  it("does not attach a selected lab to the pending key of a replaced generic bag", () => {
    useCart.getState().add("wings-8");
    useCart.getState().setAddress("Bed-Stuy");
    const oldRequest = useCart.getState().checkoutRequestId("generic-friday-bag");
    useCart.getState().prepareCart("superbowl", { replace: true });
    const newRequest = useCart.getState().checkoutRequestId("sunday-bag");
    assert.notEqual(newRequest, oldRequest);
    useCart.getState().recordOrder(confirmedPreparedOrder("friday"), oldRequest);
    assert.equal(useCart.getState().orderLabContext, null);
    assert.equal(useCart.getState().checkoutAttempt?.key, newRequest);
    assert.equal(useCart.getState().preparedLab, "superbowl");
    assert.deepEqual(useCart.getState().lines, [{ dishId: "burrata-pizza", qty: 1 }]);
  });

  it("keeps a per-tab return path only for the matching backend-confirmed order", async () => {
    useCart.getState().prepareCart("friday");
    const requestId = useCart.getState().checkoutRequestId("friday-order");
    useCart.getState().recordOrder(confirmedPreparedOrder("friday"), requestId);
    assert.equal(useCart.getState().preparedLab, null);
    assert.equal(labForOrder(useCart.getState().orderLabContext, ORDER.id), "friday");
    await useCart.persist.rehydrate();
    assert.equal(labForOrder(useCart.getState().orderLabContext, ORDER.id), "friday");
    useCart.getState().prepareCart("superbowl");
    assert.equal(
      labForOrder(useCart.getState().orderLabContext, ORDER.id),
      "friday",
      "preparing Alex's meal cannot relabel Omar's confirmed order",
    );
    useCart.getState().recordOrder(ORDER);
    assert.equal(
      useCart.getState().orderLabContext,
      null,
      "a response without the active request key cannot inherit Alex's lab",
    );
  });

  it("clears draft lab context for an empty or reset bag and keeps no-op edits unchanged", () => {
    useCart.getState().prepareCart("midweek");
    useCart.getState().setQty("spinach-chive-dumplings", 1);
    useCart.getState().setAddress("Lower East Side");
    useCart.getState().clearPromo();
    useCart.getState().remove("missing-item");
    assert.equal(useCart.getState().preparedLab, "midweek");
    useCart.getState().remove("spinach-chive-dumplings");
    assert.equal(useCart.getState().preparedLab, null);
    useCart.getState().prepareCart("friday");
    useCart.getState().clear();
    assert.equal(useCart.getState().preparedLab, null);
    useCart.getState().prepareCart("superbowl");
    useCart.getState().startNewOrder();
    assert.equal(useCart.getState().preparedLab, null);
  });

  for (const lab of ["friday", "superbowl"] as const) {
    it(`retains ${lab}'s return path through customization while rotating changed request keys`, async () => {
      useCart.getState().prepareCart(lab);
      const original = useCart.getState().checkoutRequestId("original-bag");
      useCart.getState().setQty(PREPARED_ORDERS[lab].dishId, 2);
      assert.equal(useCart.getState().checkoutAttempt, null);
      useCart.getState().applyPromo("GAMEDAY40");
      useCart.getState().setAddress("Greenpoint");
      useCart.getState().add("smash-stack");
      assert.equal(useCart.getState().preparedLab, lab);
      const next = useCart.getState().checkoutRequestId("customized-bag");
      assert.notEqual(next, original);
      assert.equal(useCart.getState().checkoutRequestId("customized-bag"), next);
      assert.equal(useCart.getState().checkoutAttempt?.lab, lab);
      await useCart.persist.rehydrate();
      assert.equal(useCart.getState().checkoutAttempt?.key, next);
      useCart.getState().recordOrder(
        {
          ...confirmedPreparedOrder(lab),
          address: "Greenpoint",
          promo_code: "GAMEDAY40",
        },
        next,
      );
      assert.equal(labForOrder(useCart.getState().orderLabContext, ORDER.id), lab);
      assert.equal(useCart.getState().lines.length, 0);
    });
  }

  it("cannot empty a new bag or attach its lab when an older checkout responds late", () => {
    useCart.getState().prepareCart("friday");
    const oldRequest = useCart.getState().checkoutRequestId("friday-pending");
    useCart.getState().prepareCart("superbowl", { replace: true });
    const newRequest = useCart.getState().checkoutRequestId("sunday-pending");
    useCart.getState().recordOrder(confirmedPreparedOrder("friday"), oldRequest);
    assert.equal(useCart.getState().order?.id, ORDER.id);
    assert.deepEqual(useCart.getState().lines, [{ dishId: "burrata-pizza", qty: 1 }]);
    assert.equal(useCart.getState().checkoutAttempt?.key, newRequest);
    assert.equal(useCart.getState().preparedLab, "superbowl");
    assert.equal(useCart.getState().orderLabContext, null);
    assert.equal(useCart.getState().newOrderDraft, true);
    const sunday = {
      ...confirmedPreparedOrder("superbowl"),
      id: "AE-000002",
      placed_at: "2026-08-31T12:01:00Z",
    };
    useCart.getState().recordOrder(sunday, newRequest);
    useCart.getState().recordOrder(confirmedPreparedOrder("friday"), oldRequest);
    assert.equal(useCart.getState().order?.id, sunday.id);
    assert.equal(labForOrder(useCart.getState().orderLabContext, sunday.id), "superbowl");
  });
});
