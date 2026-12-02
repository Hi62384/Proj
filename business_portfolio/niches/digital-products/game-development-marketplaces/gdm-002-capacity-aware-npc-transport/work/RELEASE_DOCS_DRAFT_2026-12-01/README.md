# Advanced Capacity-Aware NPC Transport System

**INTERNAL DRAFT — NOT FOR CUSTOMER DISTRIBUTION.** License, copyright holder, release version and support terms are unresolved. See `CANDIDATE_STATUS.md` in the local review folder; that status sidecar is not part of the 26-file manifest.

This Godot 4 add-on provides a coordinator and seat ledger for passenger journeys on recurring transport services. It manages capacity claims, boarding and alighting acknowledgments, route changes, cancellation, disruption recovery and validated save snapshots. An optional bridge lets a game connect its existing passenger controller to coordinator movement requests.

## What it does

- Validates stops, vehicles, services and recurring schedules.
- Allocates finite vehicle capacity and issues stable, acknowledgeable journey events.
- Supports transfers, destination changes, service/stop availability changes and safe recovery requests.
- Audits configured vehicle continuity over a bounded schedule horizon when conservative empty-travel times are provided.
- Provides an optional controller bridge and editor stop-marker helper.

The add-on coordinates logical journeys; it does not move vehicles, create navigation meshes or provide general NPC pathfinding, collision avoidance, crowd behavior or game-object persistence. The host game supplies physical movement, collision and safety checks, current world state and trusted persistence. A game must verify that boarding, alighting or recovery actually completed before acknowledging it.

## Included examples in the reviewed candidate

The internal QA build contains a simulated quickstart, a small scripted two-platform physical transfer, one two-passenger game-owned yielding scenario, and a two-platform configured-route dispatch scene. These fixed integration examples are not general physics, crowd-scaling or collision-free guarantees. The final release file list has not been selected.

## Getting started

For the reviewed candidate's steps, see `INSTALLATION.md`. See `API.md` for configuration, tick ordering, events, controller integration, snapshots and recovery. See `COMPATIBILITY.md` and `PERFORMANCE.md` for the bounded current test evidence and limitations.

## Current verification scope (draft)

The exact local owner-review candidate contains 26 manifest entries: 24 add-on, example and product-document files plus two internal terms drafts. It passed manifest/hash verification for all 26 entries and all four bundled examples plus editor plugin discovery on Godot 4.4.1, 4.5.1, 4.5.2, 4.6.3 and 4.7.2 on one Windows x86-64 host. This verifies the listed docs' identity and presence in the test project; it is not editorial, legal or customer acceptance. A separate synthetic temporary game passed 42/42 integration scenarios on 4.5.2, 4.6.3 and 4.7.2; the 4.7.2 rerun on 2026-12-02 also passed 42/42, with all 12 add-on files hash-matched to the tested fixture. See the dated internal evidence reports. These results do not establish compatibility with other operating systems, hardware, renderers, commercial projects or arbitrary architectures. Earlier constrained headless runs observed callback intervals of 133.167 ms and 240.286 ms on Godot 4.4.1; a later 14-run instrumented repeat across Godot 4.4.1, 4.5.2, 4.6.3 and 4.7.2 observed no interval above 100 ms (maximum 34.693 ms). The earlier cause remains unknown; non-reproduction does not prove a fix or worst-case limit. These were callback intervals, not rendered-FPS measurements. The candidate and all terms remain internal drafts; no customer file set, legal terms, destination or release has been approved.

## Release fields still pending

- Customer license, copyright holder/year and third-party notices.
- Accurate AI disclosure for AI-assisted code/documentation work, checked against the final file set and chosen destination's required fields.
- Final package version, exact included file list and release manifest.
- Destination-compatible customer terms, support/update/refund scope and contact method.
- Price, destination, compatibility commitment and performance wording.

This draft is based on an unlicensed internal review candidate and is not a grant of rights, support promise or approved product listing.
