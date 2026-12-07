# AgentEats food-image audit

Reviewed 17 September 2026 against the 15-dish catalog, eight kitchens, storefront
cards and dish pages. These are illustrative menu images for fictional kitchens,
not photographs of real restaurant inventory.

## Findings and decisions

The collection already covers eight food categories, eight vegetarian dishes
(including four vegan dishes), and several distinct preparations. It needs
stronger photographic variety before it needs a larger catalog. Most original
images share warm beige surfaces, close three-quarter angles and pronounced
highlights. The original food assets also total about 10 MB.

The storefront's former **All** control showed only four occasion picks while
search and category filters exposed the broader catalog. Separate **Popular** (then
named **For this shift**) and **All dishes** controls make the existing variety
discoverable.

| Asset | Decision | Visual reason |
| --- | --- | --- |
| `wings.jpg` | Replace | Use a clear individual portion, restrained glaze and a diner plate on a steel counter. |
| `wings-hero.jpg` | Replace | The forty-wing sharing dish was pictured as a small plate. Use a substantial catering pan, not an individual serving. |
| `burger.jpg` | Replace | The double smash description needs two visible patties. Reduce artificial cheese drips and use a casual diner setting. |
| `dumplings.jpg` | Replace | The ten-piece menu portion showed six. Use ten separate handmade dumplings in the steamer. |
| `ramen.jpg` | Replace | Simplify the oversized seafood arrangement; show recognizable shrimp, squid rings and noodles in a naturally lit blue bowl. |
| `tacos.jpg` | Replace | Retain three carnitas tacos, with tender pork texture and a blue plate that separates them from the vegetarian taco image. |
| `mushroom-smash.jpg` | Keep | The visible mushroom-bean patty distinguishes it from the beef burger. |
| `pizza.jpg` | Keep | Clear charred crust, cheese and basil; a distinct preparation from the burrata pie. |
| `burrata-pizza.jpg` | Keep | Recognizable tomato and torn cheese, a useful red-and-white counterpoint. |
| `tofu-noodles.jpg` | Keep | Tofu and bok choy remain easy to identify at card size. |
| `spinach-chive-dumplings.jpg` | Keep | The opened dumpling exposes the vegetable filling. |
| `eggplant-tacos.jpg` | Keep | Eggplant, beans and crema distinguish the vegan option. |
| `salmon.jpg` | Keep | Clearly recognizable fish and blistered tomatoes. |
| `cake.jpg` | Keep | Natural crumb and berries supply a lighter dessert image. |
| `cauliflower-gochujang.jpg` | Keep | Recognizable florets and cut surfaces clearly distinguish it from chicken. |
| `cauliflower-gochujang-hero.jpg` | Keep | Its wide crop serves the vegetarian banner. |

All retained images receive delivery compression without changing their content.
The replacement images use neutral daylight, realistic food texture and varied
tableware rather than one repeated beige studio treatment. Individually countable
servings are visually reviewed; the overlapping sharing pan illustrates serving
format rather than proving an exact count from a photograph.

## Production constraints

- Keep all existing dish IDs, prices, dietary tags and nutrition entries.
- Preserve the existing illustrative-image disclosure and fictional portraits.
- Deliver same-origin JPEGs under 400 KiB each with sufficient detail for dish pages.
- Serve each photograph at the width its slot renders, as AVIF, then the JPEG.
- Defer offscreen dish and kitchen card images; keep primary dish images eager.
- Review the 4:3 card crop, mobile crop and full dish-page image.
- Do not add claims about real reviews, customer activity or real restaurant photography.

The exact generation/edit prompts and selected-file provenance are recorded in
`food-image-prompts.json`. Built-in image generation is used; no external stock
photography or image API credentials are needed.

## Validation

All sixteen food assets total 5,635,475 bytes, down from 10,033,277 bytes
(a 43.8% reduction). Each is under 400 KiB, with a maximum edge of 1440 pixels.
The selected image prompts, original hashes, final hashes and individual JPEG
quality settings are retained in the provenance manifest.

The browser acceptance suite covers all 15 dish pages at 1440, 390 and 320 pixels,
every category, eight vegetarian choices, search beyond occasion picks, all eight
kitchens, and adding a dish to the local bag. It compares served image bytes with
the source files and checks image decoding, page overflow and browser errors.
It never submits an order. Run it with `npm run test:e2e:food` against a built app;
`AGENTEATS_UI_TEST_URL` selects the target. CI runs it alongside acceptance.

Local type checking, lint, app/workshop tests, platform tests, the hosted Node
build, food browser acceptance and browser acceptance passed. These checks
verify the presentation and existing navigation, not a new live incident trial.

## Responsive copies

`agenteats-app/scripts/food-variants.mjs` writes an AVIF copy of every JPEG in
`agenteats-app/public/food/` at 480, 800 and 1440 pixels wide (`<name>-<width>.avif`). The
storefront serves them through `<picture>` with `srcset` and `sizes`; a browser without AVIF
gets the JPEG. Run `node scripts/food-variants.mjs` in `agenteats-app/` after adding or
replacing a photograph; it needs `cwebp` and `dwebp` (for the lossless resize) and `avifenc`
on `PATH`. It also writes `scripts/food-variants.json`: the encoders' versions (cwebp and dwebp
1.6.0, avifenc 1.4.2 with aom 3.14.1) and the SHA-256 of every photograph and copy. With those
versions it reproduces the committed copies byte for byte. `src/lib/catalog.test.ts` fails
when a photograph or a copy no longer matches the manifest, when a copy is missing or larger
than its JPEG, or when `public/food` holds a file the manifest does not record.

The 48 copies total 2,442,476 bytes. A card on a phone fetches a 480 or 800 px AVIF of 9 to
51 KB instead of a 268 to 398 KB JPEG. A WebP tier was tried and dropped: it served only
browsers with WebP but no AVIF, which the JPEG serves correctly.
