# Current AgentEats visual guide

This is the current visual reference for the storefront and the three workshop incidents. The storefront image is a direct browser capture of a local production build on **28 September 2026**. The four Incident Lab images were recaptured from a local production build on **4 December 2026** after the map moved to Census Bureau TIGER/Line data; the three that show the map (Midweek, Friday and Sunday) were captured again on **7 December 2026** after the map gained its first-party neighbourhood labels. All five are at 1440 × 960 in the light appearance with reduced motion. They show the actual menu imagery, navigation and fictional customer personas. They are viewport captures; scroll the application to review the remaining controls and evidence.

[Capture provenance](provenance.json) records each timestamp, route, image checksum, the responses each page received and the source commit the build came from.

The build ran without a workshop backend. One labelled fixture answered the storefront's latest-order route: no order for the storefront, and a placed order for the Incident Lab pages, so they show the hand-off from a first order. Every other workshop route answered 503. No order or recovery was executed to create these images. Fictional customer scenes and recorded results keep their own labels and run identities; these captures do not establish a hosted deployment, a fresh Workshop Studio event, or live incident recovery.

## Storefront

Route `/`. The participant finds food under **What are you craving?**, applies GAMEDAY40 and places a workshop order before entering Incident Lab, as the **Workshop** steps under the header say. This capture illustrates the current storefront; it is not proof that an order was submitted.

![AgentEats storefront with the craving search, food categories, the Big flavor and GAMEDAY40 tiles, the Workshop steps and the Incident Lab link.](storefront.jpg)

## Incident week

Route `/lab`. The participant moves through Midweek Munch, Friday Frenzy and Super Bowl Sunday, each with one lead customer and the same six tasks. After a first order, **Start Midweek Munch** is the page's one filled action.

![Incident Lab week with the three labs, their lead customers Maya R, Omar F and Alex K, and Start Midweek Munch.](incidents.jpg)

## Midweek Munch

Route `/lab/midweek?step=impact`. **Maya R is a fictional customer.** Her checkout fails after the release. The recorded mechanism affects requests routed through the starved service; the other service still commits. Recovery requires both services to adopt the persistent correction and every accepted order to reconcile.

![Midweek Munch at step 1, Customer impact, showing fictional customer Maya R, the checkout failure, the six-step progress bar and the scenario map.](midweek.jpg)

## Friday Frenzy

Route `/lab/friday?step=impact`. **Omar F is a fictional customer.** His chosen restaurant times out behind a settlement transaction, as does Alex K's order from Chelsea, while Maya R orders elsewhere and succeeds. Classify the blocker, respect the protected owner and prove payment exactly once independently of checkout.

![Friday Frenzy at step 1 showing fictional customer Omar F, the restaurant timeout, Alex K also affected, Maya R unaffected and the scenario map.](friday.jpg)

## Super Bowl Sunday

Route `/lab/superbowl?step=impact`. **Alex K is a fictional customer.** His order is confirmed but the kitchen has not received it, and a halftime export holds back cleanup of the session table. Recovery must deliver every missing order exactly once from the preserved replication slot, then release the export's horizon so VACUUM can reclaim the table.

![Super Bowl Sunday at step 1 showing fictional customer Alex K, orders that have not reached the kitchen and the scenario map.](superbowl.jpg)

## Repository README images

The repository [README](../../README.md) shows two images from the Workshop Studio package's
`static/screenshots/`; [provenance](provenance.json) (`readme_images`) records their hashes and
sources.

- `incident-lab-evaluate.jpg`: Midweek Munch's Evaluate task, captured on a Workshop Studio test
  event on 25 October 2026 while an agent walked the labs through the Incident Lab's buttons. That
  comparison passed 3 of 7 checks without the skill and 7 of 7 with it.
- `customers.png`: the three fictional customers, drawn from the app's own portraits and resized
  to stay under the repository's 500 KB file limit.

## Reuse and maintenance

The app's source imagery remains authoritative: [Maya R](../../agenteats-app/public/people/maya-r.jpg), [Omar F](../../agenteats-app/public/people/omar-f.jpg), [Alex K](../../agenteats-app/public/people/alex-k.jpg), and the [food asset directory](../../agenteats-app/public/food/). These are fictional workshop personas and illustrative food assets. Reuse the existing artwork instead of creating competing portraits or mock screens.

The sibling Workshop Studio package contains byte-identical copies in `static/screenshots/` and embeds these same images on slides 12–16 of its editable `static/architecture/agenteats-dba-agent-architecture.pptx`, which shows the platform, the policy boundary and the three incidents as built on 28 September 2026. The deck is not a second copy in this source repository.

Recapture all affected pages after a material UI or scenario change. Inspect the actual browser output, update checksums and the source commit, then update the Studio copies and corresponding slides together. Never change a historical capture's date or relabel a screenshot as recovery evidence.
