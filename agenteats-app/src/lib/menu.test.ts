import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { DISHES } from "./catalog.ts";
import {
  deliveryPlace,
  isSearch,
  matchesMenuFilter,
  matchesSearch,
  menuDishes,
  noResults,
  nothingFor,
  resultsHeading,
  searchOutcome,
  useMenu,
} from "./menu.ts";

const ids = (filter: Parameters<typeof menuDishes>[0], query: string) =>
  menuDishes(filter, query).map((dish) => dish.id);

describe("menu filters", () => {
  it("includes vegetarian and vegan dishes in the vegetarian filter", () => {
    const matches = DISHES.filter((dish) => matchesMenuFilter(dish, "vegetarian"));

    assert.equal(matches.length, 8);
    assert.ok(matches.some((dish) => dish.dietary === "vegetarian"));
    assert.ok(matches.some((dish) => dish.dietary === "vegan"));
    assert.ok(matches.every((dish) => dish.dietary));
  });

  it("keeps cuisine filtering independent of dietary tags", () => {
    const wings = DISHES.filter((dish) => matchesMenuFilter(dish, "wings"));

    assert.ok(wings.some((dish) => dish.id === "gochujang-cauliflower"));
    assert.ok(wings.some((dish) => dish.id === "wings-40"));
  });

  it("opens on Popular, the catalog's featured dishes, the same every day", () => {
    assert.equal(useMenu.getState().filter, "popular");
    assert.deepEqual(
      ids("popular", ""),
      DISHES.filter((dish) => dish.featured).map((dish) => dish.id),
    );
  });
});

describe("menu search", () => {
  it("searches the whole menu from Popular, and within a cuisine or dietary filter", () => {
    assert.deepEqual(ids("popular", " Tofu "), ["tofu-noodles", "spinach-chive-dumplings"]);
    assert.deepEqual(ids("dumplings", "tofu"), ["spinach-chive-dumplings"]);
    assert.deepEqual(ids("all", "no such dish"), []);
  });

  it("matches a category and a kitchen's cuisine", () => {
    assert.deepEqual(ids("popular", "burgers"), ["smash-stack", "mushroom-smash"]);
    assert.deepEqual(ids("popular", "noodles"), ["seafood-ramen", "tofu-noodles"]);
    assert.deepEqual(ids("popular", "Korean"), ["seafood-ramen", "tofu-noodles"]);
    assert.deepEqual(ids("popular", "ramen"), ["seafood-ramen", "tofu-noodles"], "a ramen kitchen");
    assert.deepEqual(ids("popular", "mexican"), ["carnitas", "eggplant-tacos"]);
    assert.deepEqual(ids("popular", "dessert"), ["oil-cake"]);
  });

  it("forgives plurals both ways", () => {
    for (const [one, many] of [
      ["burger", "burgers"],
      ["pizza", "pizzas"],
      ["tomato", "tomatoes"],
      ["berry", "berries"],
      ["noodle", "noodles"],
      ["taco", "tacos"],
      ["dumpling", "dumplings"],
      ["pie", "pies"],
      ["wing", "wings"],
    ]) {
      assert.ok(ids("popular", one).length > 0, one);
      assert.deepEqual(ids("popular", one), ids("popular", many), `${one} and ${many}`);
    }
    assert.deepEqual(ids("popular", "tomatoes"), ["burrata-pizza", "roast-salmon"]);
    assert.deepEqual(ids("popular", "berry"), ["oil-cake"]);
  });

  it("matches the start of a word, never the middle of one", () => {
    assert.deepEqual(ids("popular", "ram"), ["seafood-ramen", "tofu-noodles"], "as they type");
    assert.deepEqual(ids("popular", "fries"), [], "not the pan-fried dumplings");
    assert.deepEqual(ids("popular", "rices"), [], "not the American kitchens");
    assert.deepEqual(ids("popular", "rice"), ids("popular", "rices"));
    assert.deepEqual(ids("popular", "es"), []);
  });

  it("stems only real plurals", () => {
    const dish = (description: string) => ({ ...DISHES[0], description });
    assert.ok(matchesSearch(dish("Lamb curry, rice."), "curries"), "-ies is -y");
    assert.ok(matchesSearch(dish("A box of six."), "boxes"), "-es after x");
    assert.ok(!matchesSearch(dish("Not spicy."), "notes"), "-es after t is only -s");
  });

  it("treats a single letter as no search", () => {
    const popular = ids("popular", "");
    assert.deepEqual(ids("popular", "a"), popular);
    assert.deepEqual(ids("popular", " a "), popular);
    assert.equal(ids("all", "a").length, DISHES.length);
    assert.equal(isSearch("a"), false);
    assert.equal(isSearch("ab"), true);
    assert.deepEqual(ids("popular", "a burger"), ids("popular", "burger"));
  });

  it("needs every word, and counts a vegan dish as vegetarian", () => {
    assert.deepEqual(ids("popular", "vegan tacos"), ["eggplant-tacos"]);
    const vegetarian = ids("popular", "vegetarian");
    assert.ok(vegetarian.includes("tofu-noodles"), "vegan is vegetarian");
    assert.ok(vegetarian.includes("nonna-pie"));
  });

  it("names the results and the empty state for a customer", () => {
    assert.equal(resultsHeading(1, " ramen "), "1 dish for “ramen”");
    assert.equal(resultsHeading(3, "vegan"), "3 dishes for “vegan”");
    assert.equal(noResults("sushi"), "Nothing for “sushi” yet. Try wings, ramen or vegan.");
    assert.equal(nothingFor(" sushi "), "Nothing for “sushi” yet.");
    assert.equal(searchOutcome(2, "ramen"), "2 dishes for “ramen”");
    assert.equal(searchOutcome(0, "sushi"), noResults("sushi"));
  });

  it("remembers a submitted search until the customer types or browses again", () => {
    useMenu.getState().search("tofu");
    useMenu.getState().submit();
    assert.equal(useMenu.getState().submitted, "tofu");
    useMenu.getState().search("tofu n");
    assert.equal(useMenu.getState().submitted, null);
    useMenu.getState().submit();
    useMenu.getState().browse("popular");
    assert.equal(useMenu.getState().submitted, null);
  });

  it("keeps searching and browsing apart", () => {
    useMenu.getState().browse("burgers");
    useMenu.getState().search("ramen");
    assert.deepEqual(
      { query: useMenu.getState().query, filter: useMenu.getState().filter },
      { query: "ramen", filter: "popular" },
    );
    useMenu.getState().browse("wings");
    assert.deepEqual(
      { query: useMenu.getState().query, filter: useMenu.getState().filter },
      { query: "", filter: "wings" },
    );
    useMenu.getState().browse("popular");
  });

  it("names a delivery area as a sentence would", () => {
    assert.equal(deliveryPlace("Lower East Side"), "the Lower East Side");
    assert.equal(deliveryPlace("Chelsea"), "Chelsea");
    assert.equal(deliveryPlace("  "), "the Lower East Side");
  });
});
