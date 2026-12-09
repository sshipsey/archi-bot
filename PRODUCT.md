# Product

<!-- impeccable:product-schema 1 -->

## Platform

web

## Users
Players in a private, roughly month-long Archipelago multiworld run among friends, mostly on desktop while they play. They open the page to check how everyone's games are going and to report their own IRL ("manual") checks. The host and admins use the same page; there are no per-user accounts.

## Product Purpose
A companion page to the `ship-archi` Discord bot that watches one archipelago.gg room. It does two jobs, equally important day to day:
- **Progress:** a tracker-style overview of every slot (game, checks done / total, goal status, last activity).
- **Release:** for manual slots that have no game client (IRL goals), a list of their locations with a Release button, so a player can report a finished milestone and send its item to another player.

Success: players can see where the multiworld stands at a glance, and report an IRL check in a few clicks without ever needing an admin.

## Positioning
Unlike general Archipelago trackers, it can *act*: it releases manual locations through the room's admin command, restricted to manual slots and unchecked locations, with confirmation that the item actually went out.

## Operating Context
- Shared by one password among the players (the host has a second, admin password for setting player groups); Discord is where the group talks and where the bot posts completion announcements with images.
- Releases are irreversible in a live multiworld, so every release goes through a "this can't be undone" confirmation and the page always shows whether the check landed.
- The bot holds admin only for the seconds a release takes; a human logged in as admin blocks releases until they log out.

## Capabilities and Constraints
- Server-rendered pages (FastAPI + Jinja2 templates in `bot/web/templates/`, `bot/web/static/style.css`) with htmx for partial updates; no frontend build step. The overview refreshes every 30 seconds; expanded check lists must survive refreshes.
- Runs on a small GCP e2-micro behind Caddy at archipelago.shipsey.io; keep pages light.
- Must stay usable at phone widths even though desktop is the main use.
- Exact user-facing copy for release refusals and confirmations is fixed in `docs/superpowers/plans/2026-12-08-web-ui-manual-release.md` (Global Constraints).
- Terminology: *slot* (a player's game in the multiworld), *check* / *location*, *release*, *manual slot* (IRL goals, e.g. `Ship_IRL`, `Frank_IRL`, `Olivia_SM64`), *goal*.

## Brand Commitments
Match the Discord bot: the bot is called `ship-archi`, and its voice is casual and playful (its announcements use the animated ravecat emoji). The page should feel like part of the same friendly group project, not an enterprise tool, while release confirmations stay plain and unambiguous.

## Evidence on Hand
- No logo, illustrations or brand assets exist in the repo; the ravecat is a Discord custom emoji, not a local file.
- No testimonials, usage data or screenshots exist; don't invent any.

## Product Principles
1. A release is irreversible: make what will happen, and whether it happened, impossible to misread.
2. Progress at a glance: the state of the whole multiworld should read in seconds.
3. Friends' project, friendly tone: playful where it's safe, never on confirmations or errors.
4. Light and dependable: small server, no build step, works on any device.
