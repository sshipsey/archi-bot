---
version: 1
slug: "bot-web-templates-overview-html"
primary_target: "bot/web/templates/overview.html"
related_targets: ["bot/web/templates/_table.html","bot/web/templates/login.html"]
---

# Surface: overview (archipelago.shipsey.io)

Scope: the signed-in overview page (bot/web/templates/overview.html with _table.html, _checks.html, _check_row.html, base.html) plus login.html. Mode: Operate.

Audience/job: friends in a month-long Archipelago multiworld (~66 slots, ~9 players) check room progress and send real-life (manual) checks. Desktop second monitor mostly, phones too. Constraints: htmx, no build step, light page on an e2-micro, 30s refresh, open panels survive refresh. Release copy may be rewritten (user approved); update tests to match. Grouped by player (user choice). Must not feel slick/corporate, break on phones, or be heavy.

## Direction contract

THESIS: The room is tonight's line-up. ship-archi's page wears a 90s rave flyer's type, colour and billing on top of a calm, standard tracker table; it refuses the dark Discord-grey dashboard every tracker ships.

OWN-WORLD: White page ground. UV purple #6b2bd9 header band, acid yellow #e6ff3a summary field closed by a heavy 6px ink rule, ink #141414, hot pink #ff2e93 reserved for the one action (Send check) and its success. Wide heavy display caps (Unbounded 900, Archivo Black fallback) for name, group headings, summary numerals; system sans for rows. Square corners, 2px ink borders, hard 3px offset ink shadows on action buttons. Table rows calm: hairlines, tabular figures, purple progress bars, yellow GOAL chip.

STORY: A player sees how the whole room stands in seconds (66 worlds, checks, goals), finds their real-life checks at the top, finds any friend in a billed group, sends a real-life check through a plain confirm that names what goes out, and sees it land with a strobe.

FIRST VIEWPORT: Purple header (ship-archi, room link, updated, log out). Yellow summary: worlds count at ~84px, checks and goals at ~44px, last active right. Real-life checks strip with pink Send check buttons. Filter input. Player groups as billed acts ("FRANK · 13 SLOTS") with calm tables.

FORM: Ravecat Flyer, position 1 on the ordered list (taken as Impeccable's pick over the assigned position 7). seed:8204d4b78641d308

Signature move: a sent check strobes once: stacked pink/purple/yellow offset bars on the row edge and a "sent!" tag with stacked offset shadows; reduced motion shows the final state only.

FINISH: unreviewed and undocumented is unfinished; this build ends with the finish review, the verdict, DESIGN.md, and every shipping raster carrying its provenance

## Adaptations (recorded at finish review)
- Unbounded ships at weight 800 only (one file), not 900: the user named "a heavy page" as wrong.
- "tracker updated" sits in the summary's right block rather than the header band, because it refreshes with the live region and the band does not.
- Real-life checks are open-then-pick rather than one-tap "Send check N" in the strip: PRODUCT principle 1, the player must see and choose which check goes out.
- The confirm dialog's 8px UV offset shadow extends the world's offset device from buttons to the one modal.
- The confirm says "another player": the page has no scout data for who receives a location's item, so it can't name them truthfully.
- Pink is limited to Send check, the confirm's Send it, and the sent! tag; the slot count pills are ink on acid.
