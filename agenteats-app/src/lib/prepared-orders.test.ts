import assert from "node:assert/strict";
import { access } from "node:fs/promises";
import { describe, it } from "node:test";
import {
  isPreparedOrderLab,
  labForOrder,
  matchesPreparedOrder,
  PREPARED_ORDERS,
  preparedOrder,
  type PreparedOrderLab,
} from "./prepared-orders.ts";

describe("prepared storefront meals", () => {
  it("uses three distinct catalog meals and portraits, with existing images", async () => {
    const labs: PreparedOrderLab[] = ["midweek", "friday", "superbowl"];
    const meals = labs.map(preparedOrder);
    assert.deepEqual(
      meals.map((meal) => meal.customer),
      ["Maya R", "Omar F", "Alex K"],
    );
    assert.deepEqual(
      meals.map((meal) => meal.dish.id),
      ["spinach-chive-dumplings", "wings-8", "burrata-pizza"],
    );
    assert.deepEqual(
      meals.map((meal) => meal.kitchen.id),
      ["canal", "red-hook", "greenpoint"],
    );
    for (const meal of meals) {
      await access(new URL(`../../public${meal.portrait}`, import.meta.url));
      await access(new URL(`../../public${meal.dish.image}`, import.meta.url));
      await access(
        new URL(`../../public${meal.dish.image.replace(".jpg", "-480.avif")}`, import.meta.url),
      );
    }
  });

  it("requires the exact bag, delivery area and promotion choice for an unchanged order", () => {
    const meal = PREPARED_ORDERS.friday;
    const lines = [{ dishId: meal.dishId, qty: 1 }];
    assert.equal(matchesPreparedOrder("friday", lines, meal.area, null), true);
    assert.equal(matchesPreparedOrder("friday", lines, "Chelsea", null), false);
    assert.equal(matchesPreparedOrder("friday", lines, meal.area, "GAMEDAY40"), true);
    assert.equal(matchesPreparedOrder("friday", lines, meal.area, "OTHER10"), false);
    assert.equal(matchesPreparedOrder("friday", [{ ...lines[0], qty: 2 }], meal.area, null), false);
    assert.equal(matchesPreparedOrder("midweek", lines, meal.area, null), false);
  });

  it("routes only a matching confirmed order back to its own lab", () => {
    const context = { lab: "friday" as const, orderReference: "AE-000012" };
    assert.equal(labForOrder(context, "AE-000012"), "friday");
    assert.equal(labForOrder(context, "AE-000013"), null);
    assert.equal(labForOrder(context, null), null);
    assert.equal(labForOrder(null, "AE-000012"), null);
    assert.equal(isPreparedOrderLab("__proto__"), false);
    assert.equal(isPreparedOrderLab(undefined), false);
    assert.equal(
      labForOrder({ ...context, lab: "unknown" as PreparedOrderLab }, "AE-000012"),
      null,
    );
  });
});
