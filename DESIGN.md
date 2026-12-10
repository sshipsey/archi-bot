---
name: ship-archi
description: A 90s rave flyer's type and colour billed over a calm Archipelago tracker table.
colors:
  uv: "#6b2bd9"
  uv-deep: "#4f1aa8"
  acid: "#e6ff3a"
  pink: "#ff2e93"
  ink: "#141414"
  ink-2: "#4a4458"
  ink-3: "#6b6578"
  paper: "#ffffff"
  wash: "#f5f3f8"
  rule: "#e4e1ea"
  error: "#b00020"
typography:
  display:
    fontFamily: "Unbounded, Archivo Black, sans-serif"
    fontSize: "clamp(44px, 6vw, 84px)"
    fontWeight: 800
    lineHeight: 0.92
    letterSpacing: "-0.01em"
  headline:
    fontFamily: "Unbounded, Archivo Black, sans-serif"
    fontSize: "clamp(22px, 2.2vw, 30px)"
    fontWeight: 800
    lineHeight: 1
    letterSpacing: "-0.01em"
  title:
    fontFamily: "Unbounded, Archivo Black, sans-serif"
    fontSize: "clamp(30px, 3vw, 44px)"
    fontWeight: 800
    lineHeight: 1
    letterSpacing: "-0.01em"
  body:
    fontFamily: "DM Sans, Segoe UI, system-ui, -apple-system, Roboto, Helvetica Neue, Arial, sans-serif"
    fontSize: "15px"
    fontWeight: 400
    lineHeight: 1.45
    fontFeature: "tnum"
  label:
    fontFamily: "DM Sans, Segoe UI, system-ui, -apple-system, Roboto, Helvetica Neue, Arial, sans-serif"
    fontSize: "12px"
    fontWeight: 700
    letterSpacing: "0.04em"
rounded:
  none: "0px"
spacing:
  gutter: "clamp(16px, 3.4vw, 48px)"
  xs: "6px"
  sm: "10px"
  md: "14px"
  lg: "24px"
  xl: "28px"
components:
  button-go:
    backgroundColor: "{colors.pink}"
    textColor: "{colors.ink}"
    rounded: "{rounded.none}"
    padding: "8px 18px"
    height: "40px"
  button-ghost:
    backgroundColor: "transparent"
    textColor: "{colors.ink}"
    rounded: "{rounded.none}"
    padding: "8px 18px"
    height: "40px"
  button-ghost-hover:
    backgroundColor: "{colors.wash}"
  button-line:
    backgroundColor: "transparent"
    textColor: "{colors.paper}"
    rounded: "{rounded.none}"
    padding: "5px 14px"
    height: "36px"
  button-line-hover:
    backgroundColor: "{colors.uv-deep}"
  input-text:
    backgroundColor: "{colors.paper}"
    textColor: "{colors.ink}"
    rounded: "{rounded.none}"
    padding: "0 14px"
    height: "44px"
  header-band:
    backgroundColor: "{colors.uv}"
    textColor: "{colors.paper}"
    height: "64px"
  summary-field:
    backgroundColor: "{colors.acid}"
    textColor: "{colors.ink}"
    padding: "28px 48px 26px"
  chip-goal:
    backgroundColor: "{colors.acid}"
    textColor: "{colors.ink}"
    typography: "{typography.label}"
    rounded: "{rounded.none}"
    padding: "2px 9px"
  pill-count:
    backgroundColor: "{colors.acid}"
    textColor: "{colors.ink}"
    rounded: "{rounded.none}"
    padding: "3px 10px"
  tag-sent:
    backgroundColor: "{colors.pink}"
    textColor: "{colors.ink}"
    rounded: "{rounded.none}"
    padding: "2px 9px"
  progress-bar:
    backgroundColor: "{colors.uv}"
    height: "8px"
---

# Design System: ship-archi

## Overview

**Creative North Star: "Tonight's Line-up"**

The room is billed like a 90s rave flyer. A UV purple header band, an acid yellow summary field closed by a heavy ink rule, and wide heavy display caps announce the room, each player's group, and the headline numbers the way a flyer bills its acts. Underneath, the data lives in a calm, standard tracker table on a white page: hairline rules, tabular figures, system sans. The flyer gives the page its voice; the table does the work.

The group's mascot, the dancing ravecat (`static/ravecat.gif`, self-hosted, placed through the `ravecat()` macro in `_ravecat.html`; it dances for everyone, including visitors who ask for reduced motion, by the host's choice, though the CSS pop on "sent!" still respects that setting), is stuck onto the flyer like a photo: square ink border, a few degrees of tilt, a hard UV (and on the login page, acid) offset. It appears as the header logo on every page, the rider on the dancefloor bar (and, at 100%, a conga line of five), a 20px cameo in each Goal chip, a celebration next to the "sent!" tag, the login greeter, and company while the tracker loads. It is the one place the page is allowed to be silly; it never replaces text, and decorative copies carry empty alt text.

Linked Discord members appear as square avatars in a 2px ink frame (overlapping slightly when a shared group has several): 30px with names beside group titles, 22px on real-life cards and next to Last active. Avatars load from Discord's CDN by the host's choice.

Hints live per group in a collapsed strip (acid HINTS label, counts) so nobody scrolls past other people's hints; opening one keeps it open across the 30s refresh. Inside: "go get these" then "waiting on others", priority first with an acid tag, avoid hints greyed, progression items in UV, traps in error red. The closed strip ends "N waiting on" plus who holds those items: a person's avatar and name when their group has one linked Discord member, else the group (or slot) name, most hints first.

"This is me" is a small outlined uppercase toggle at the end of each group title (not Everyone else, not the flat list). Pressed, it turns acid, reads "Your group · unpin", highlights the group name in acid, moves the group to the top and opens its hints on load. It's stored in localStorage only.

The dancefloor sits between the summary and Real-life checks: a full-width black stage carrying the whole room's progress. Acid "5,585" over "/ 17,587 checks", the percentage (one decimal, rounded down, so it never reads 100 early), a tall striped bar outlined in paper with the ravecat riding its leading edge like a slider handle, and a stage name ("Doors open", "Warming up", "Peak time", "Last tracks", "Lights up") with checks to go. It gets louder as the room does: the cat plays from a 28-frame strip (`static/ravecat-strip.webp`, built from the GIF so CSS can set its speed) at 0.25x rising exponentially to 5x; stripes run faster and shift UV → pink → acid; four blurred stage beams swing up from the floor, fading in and speeding up; and the bar gains a hard offset stack (UV, then pink, then acid). It never blinks: everything moves smoothly, each stage's stripe pair stays close in brightness, and the cat's brightest frames come round under 2 times a second even at 5x. Like the ravecat, the whole bar keeps moving for visitors who ask for reduced motion, by the host's choice. The page script pins the bar's animations to the page clock so the 30s refresh doesn't restart them.

Density is tracker density: 42px rows, five columns, every slot on one scrolling page, grouped by player once the host has set groups. Colour is loud in exactly two horizontal fields at the top and quiet everywhere else, so the eye lands on the room's standing first and then reads rows without noise. Hot pink is held back for the one irreversible action and its success. Everything is square-cornered, outlined in 2px ink, and lit by hard offset shadows only where something can be pressed or has just happened.

The page rejects the dark Discord-grey dashboard look that most trackers ship, and it stays light: one self-hosted display weight, no images, no build step.

**Dark mode** is the same flyer after dark, not a grey dashboard. The page ground turns purple-black (#131118) and text lilac white (#ece8f3, secondary #bdb5cc, tertiary #958da7); hairlines and washes darken to match. Everything bright stays exactly as bright: the UV band, the acid summary (with its light-theme ink inside), the black dancefloor (darker still, #07060a), and the acid and pink chips and buttons, which keep dark type (`--on-bright`) while their outlines and the Send button's offset turn light against the page. UV as *text* (links, ticks, focus ring, progression items) lifts to #b893ff (`--link`) so it reads on the dark ground; UV as a fill doesn't change. The switch is a bare 36px moon (a sun in dark mode) left of Log out in every header, quieter than the button beside it; the choice is kept in localStorage, and everyone starts on light (the system setting isn't consulted). A tiny head script sets the theme before first paint, so a dark page never flashes white.

The favicon is the ravecat: a 32px square crop of the GIF (`static/favicon.gif`, animated where browsers allow, starting on a purple frame), a static `favicon.ico` for browsers that ask for it, and a 180px `apple-touch-icon.png`.

**Key Characteristics:**
- White ground; colour concentrated in a purple band and an acid-yellow summary field.
- Unbounded 800 uppercase for billing (brand, summary numerals, group names, section heads); system sans for everything read.
- Square corners everywhere; 2px ink outlines on interactive and contained things.
- Hard, unblurred offset shadows on action surfaces only.
- Pink means "send": the action, its confirm, and its success tag.
- One signature motion: a sent check strobes once.

## Colors

Flyer brights (UV, acid, pink) over ink and white, with purple-tinted greys for secondary text and rules.

### Primary
- **UV Purple** (uv): the header band, link colour, focus ring, ticks, progress-bar fills, the confirm dialog's offset shadow, and the scrollbar thumb. The page's structural colour.
- **Deep UV** (uv-deep): hover fill for outlined buttons sitting on the purple band.

### Secondary
- **Acid Yellow** (acid): the summary field behind the room's headline numbers, the "N to go" count pills, the GOAL chip, the highlighted check name in the confirm dialog, and text selection.

### Tertiary
- **Hot Pink** (pink): the Send check button, the confirm's Send it button, and the "sent!" tag. Nothing else.

### Neutral
- **Ink** (ink): text, every 2px border, the 6px summary closing rule, hard offset shadows, and the progress fill once a slot reaches its goal.
- **Violet Slate** (ink-2): secondary text: group meta, section intros, game names, check counts.
- **Dusk Grey** (ink-3): tertiary text: table headers, last-seen times, idle and not-started statuses, placeholders, done checks.
- **Paper** (paper): page ground and text on the purple band.
- **Lilac Wash** (wash): hover fill for rows, toggles, and ghost buttons; the notice strip; the scrollbar track.
- **Hairline Lilac** (rule): 1px row and section dividers.
- **Warning Red** (error): error text and the notice's warning icon. Text and icon only, never a fill.

### Named Rules
**The Send Is Pink Rule.** Hot pink marks the irreversible send and its success, nothing else, with one exception: the dancefloor's stripes, beams and offset stack, where the whole room is the thing being celebrated. If any other new element turns pink, it must be sending something.

**The Two Fields Rule.** Saturated fills live in the header band and the summary field, plus the black dancefloor stage under them. Below the summary, colour appears only as small marks: bars, chips, pills, buttons.

## Typography

**Display Font:** Unbounded 800, self-hosted woff2 (latin and latin-ext subsets), with Archivo Black and sans-serif as fallbacks
**Body Font:** DM Sans (self-hosted, variable 400-700, Latin and Latin-ext), falling back through Segoe UI, system-ui, -apple-system, Roboto, Helvetica Neue, Arial

**Character:** A wide, heavy, uppercase display face bills names and numbers like a flyer line-up; a plain system sans with tabular figures keeps rows easy to scan and compare.

### Hierarchy
- **Display** (800, clamp 44 to 84px, 0.92): the summary's world count only, uppercase, no wrapping.
- **Title** (800, clamp 30 to 44px, 1): summary stat numerals. Their "of N" suffix drops to 0.55em.
- **Headline** (800, clamp 22 to 30px, 1): player group names. Section heads use the same face at a fixed 24px; the confirm heading at 22px; the brand at 26px (22px on phones); the login heading at 36px. All uppercase with -0.01em tracking.
- **Body** (400, 15px, 1.45): rows, notes, dialog copy. Tabular figures page-wide. Emphasis comes from weight (600 for meta and labels, 800 for slot names in the real-life strip), not colour.
- **Label** (700, 12px, 0.04em, uppercase): table column headers and the GOAL chip.

### Named Rules
**The Billing Rule.** The display face names things and shows headline numbers; it never sets a sentence, a row, or a button label.

**The One Weight Rule.** Unbounded ships at 800 only, as one file per subset. Display hierarchy comes from size, never from a second weight.

## Layout

A full-bleed vertical stack of horizontal bands, each padded by one fluid side gutter (clamp 16px to 48px): header band (64px min height), optional notice strip, summary field, real-life checks strip, find bar, then one section per player group, each a 100%-width table. Groups come from a mapping the host sets on the admin page (`/admin`, same header band, one slot/game/player table with a sticky acid Save bar; pink stays reserved for sending checks). With no mapping, the slots run as one untitled table. No max-width container; the table fills the window on a second monitor.

The summary is a wrapping flex row aligned to the bottom edge: the bill (world count over a sub-line) on the left, two stats, and the "last active / tracker updated" block pushed to the right. Real-life slots are outlined tiles (min 260px, max 520px) that wrap; an opened tile spans the full row.

Spacing rhythm is small and practical: 6px, 10px, 14px, and 24px for gaps; 22 to 30px for vertical section padding; 30px above each group title.

Responsive: at 900px and below the bill and the pulse block each take a full row and the pulse aligns left. At 640px and below the table header hides, Game, Status, and Last seen columns drop, a muted meta line under each slot name carries game, status, and last seen, progress bars go full width above their count, real-life tiles go full width, and the Send button indents under its check name.

## Elevation & Depth

Flat. Depth comes from borders, colour fields, and the 6px ink rule that closes the summary, never from blur. The only shadows are hard, unblurred offsets in solid colour, borrowed from offset-printed flyers, and they appear only on things that can be pressed or that report a press.

### Shadow Vocabulary
- **Action offset** (`box-shadow: 3px 3px 0 var(--ink)`): the pink Send button at rest. Grows to 4px on hover as the button lifts 1px, collapses to 1px on press as it sinks 2px.
- **Modal offset** (`box-shadow: 8px 8px 0 var(--uv)`): the confirm dialog only.
- **Sent stack** (`box-shadow: 3px 3px 0 var(--uv), 6px 6px 0 var(--acid)`): the "sent!" tag.
- **Sent edge** (`box-shadow: inset 6px 0 0 var(--pink), inset 12px 0 0 var(--uv), inset 18px 0 0 var(--acid)`): left-edge bars on a just-sent check row.

### Named Rules
**The Pressable Shadow Rule.** A hard offset shadow means "this can be pressed" or "this just happened." Tables, tiles, inputs, and static containers stay flat.

## Shapes

Square corners throughout (0px); the only circle is the loading spinner. Contained and interactive things carry a 2px ink outline: buttons, inputs, real-life tiles, count pills, the dialog. Chips and the manual badge drop to 1px. Dividers are 1px hairline lilac between rows and 2px ink under table headers and between a tile's toggle and its open panel. The chevron and disclosure marks use square line caps.

## Components

### Buttons
Tactile and blunt, like a stamped ticket.
- **Shape:** square (0px), 2px border, 40px min height, 8px by 18px padding.
- **Primary (Send):** hot pink fill, ink text at 800, ink border, 3px ink action offset. Hover lifts 1px with a 4px offset; press sinks 2px with a 1px offset (90ms ease-out). While sending it holds the 1px offset at 75% opacity with a progress cursor and an inline spinner.
- **Ghost:** transparent, 2px currentColor border, 700 weight; lilac wash on hover. Used for the confirm's "Not yet".
- **Line (on purple):** white text and border on the UV band, 36px tall; deep UV fill on hover. Used for Log out.
- **Focus:** a 3px UV outline at 2px offset, page-wide.

### Chips and Pills
- **GOAL chip:** acid fill, 1px ink border, 12px uppercase 800 text.
- **Count pill ("N to go"):** acid fill, 2px ink border, 13px 800 text, right-aligned in a real-life tile.
- **Manual badge:** 12px 700 ink text in a 1px ink outline, no fill, linking to the slot's real-life tile.

### Cards / Containers
- **Real-life tile:** paper fill, 2px ink border, square, no shadow. The full-width toggle row (52px min) shows the slot name (17px, 800), count, pill, and a chevron that rotates 90 degrees when open (120ms). The open panel sits under a 2px ink rule with 6px by 14px padding.
- **Confirm dialog:** 460px max width, 2px ink border, the 8px UV modal offset, 24px padding, over a 55% ink backdrop. It names the check (on an acid highlight) and the slot, says plainly that it can't be undone, and right-aligns Not yet and Send it.

### Inputs / Fields
- **Style:** 44px tall (46px on login), 2px ink border, square, paper fill, Dusk Grey placeholder.
- **Focus:** the page-wide 3px UV outline.
- **Error:** Warning Red 600 text below or beside the field; the field itself does not change.

### Navigation
- **Header band:** UV fill, white text, 64px min height. The brand in display caps at left, the room link in acid at 600, and Log out as a line button pushed right.

### Tracker Table
Calm and standard. Uppercase 12px Dusk Grey column heads over a 2px ink rule; 42px rows with 1px hairlines and lilac wash on hover. The Checks column pairs an 8px flat bar (UV fill; ink fill once the goal is reached) with a tabular count. Status shows the GOAL chip or a muted word.

### Sent Check (signature)
When a check lands, its row flashes acid, pink, then UV in four hard steps (700ms, once), gains the three-colour sent edge, and shows a pink "sent!" tag that pops in with its stacked offset (520ms). Under reduced motion only the final state shows.

## Do's and Don'ts

### Do:
- **Do** keep saturated fills to the UV band and the acid summary field; below them, use colour only in bars, chips, pills, and buttons.
- **Do** set names and headline numbers in Unbounded 800 uppercase at -0.01em, and everything read in the system sans with tabular figures.
- **Do** give interactive and contained elements square corners and a 2px ink outline.
- **Do** put a hard offset shadow (3px ink) on the primary action and let it lift on hover and sink on press.
- **Do** use the page-wide 3px UV focus outline at 2px offset.
- **Do** honour reduced motion by showing the final state of the strobe and pop, with no transitions.

### Don't:
- **Don't** use hot pink for anything that doesn't send a check or confirm one landed.
- **Don't** round corners or blur shadows.
- **Don't** put offset shadows on tables, tiles, inputs, or static containers.
- **Don't** load a second display weight or set body copy, rows, or button labels in the display face.
- **Don't** fill large areas with Warning Red; it is a text and icon colour.
