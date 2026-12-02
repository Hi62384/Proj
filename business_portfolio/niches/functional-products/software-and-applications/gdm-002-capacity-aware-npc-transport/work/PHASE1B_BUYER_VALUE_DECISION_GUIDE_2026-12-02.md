# GDM-002 buyer-value gate: explanation and evidence that could change it — 2026-12-02

This note explains the Phase 1b hold/no-GO recommendation at the current offer. It is not a rejection of the code, a finding that no market exists, or owner approval of the recommendation. No external outreach, purchase, listing or publication occurred.

## Why the current paid offer is no-GO

The technical candidate is real: exact-package checks pass on Godot 4.4.1, 4.5.1, 4.5.2, 4.6.3 and 4.7.2, and a synthetic integration project passed 42/42 scenarios on 4.5.2, 4.6.3 and 4.7.2. The owner also reported that the bounded hands-on acceptance check worked. That supports software behavior in the tested scope; it does not demonstrate a buyer's problem, saved work, or willingness to pay.

GDM-002's clearest potential benefit is reusable **logical** coordination: finite seat claims, recurring multi-service schedules, transfers, disruption/recovery state, save/restore validation, and a bridge into an existing game controller. The host game still supplies movement, pathfinding/navigation, physical boarding/alighting, collision and crowd behavior. The current examples are small, fixed integration scenes; the product is not a complete vehicle or crowd system.

The alternatives make the value case harder, while not proving equivalence:

- NPC Routes 3D currently advertises doors, a two-floor elevator, route recovery, five examples, a free demo, controller integration, and a US$9.99 minimum. This is a seller's product-page claim; its paid archive and sales/demand have not been verified. [Listing](https://shapita.itch.io/npc-routes-3d)
- Town Life advertises waypoints, crowds, day/night behavior and traffic for Godot 4.5 at a US$4.99 minimum. It is adjacent crowd/traffic functionality, not a described seat-ledger transfer system. [Purchase page](https://sh4rkdev.itch.io/town-life-godot/purchase)
- A free MIT Godot repository offers separate NPC routine and FIFO restaurant-queue plugins with demos/tests. It does not supply movement, navigation or saves, and combining the components is the game's responsibility. [Repository](https://github.com/grgy078033/godot-simulation-plugins)
- A public full-project transit simulation describes routes, seats, queues, transfers and rerouting, demonstrating that a sufficiently motivated game team can build related functionality in-project. It is not a tested drop-in add-on, and its asset rights are outside GDM-002's scope. [Repository](https://github.com/DocDamage/IsoCity)

These alternatives do not establish that GDM-002 is worse or that no buyer exists. They show that “has elevators,” “has crowds,” “has schedules,” or “has transit” is not a defensible unique benefit by itself. Existing price hypotheses (CAD79 and historical USD39–79) have no willingness-to-pay evidence and are not validated by unrelated competitors' minimum prices.

## What prior local comparisons actually establish

`business_portfolio/results/GDM-002/diy-comparison-2026-11-18.md` records ledger and fixed-route DIY fixtures producing the same event traces for the selected cancellation, boarding, missed-departure, disruption, restore, single-body and 20-body scenarios. Both rejected selected corrupt/stale states as tested. These are useful correctness and edge-case tests. The report explicitly says the implementations had no fair end-to-end setup/integration-time comparison; both were authored with knowledge of fixed scenarios; and the test harness and collision-free synthetic world do not represent arbitrary game projects. The comparisons therefore **did not show an advantage in behavior or labor** on those cases. That is adverse/neutral evidence, not proof that all DIY integrations are easy or that GDM-002 has no value.

## What would change the recommendation

A paid GO at a specific scope and price would need evidence on both sides of this product's claim:

1. **A buyer-relevant problem:** a target Godot simulation developer needs multi-vehicle finite-capacity dispatch, transfers, disruptions or save/restore in an existing controller, rather than only an elevator, crowd, timetable or queue.
2. **A material difference:** a reproducible task comparison shows that GDM-002 meaningfully reduces integration steps, implementation time, error rate or maintenance burden versus a competent project-specific baseline, while preserving equivalent requirements and safety. Measure both setups from a clean starting point; don't compare just line counts, pre-scripted API calls or AI generation latency.
3. **A plausible price/value fit:** the target buyer confirms the demonstrated saved effort/problem is worth a stated price. Likes, downloads, forum anecdotes, competitor prices and “I would use this” without a concrete price are interest signals, not paid-demand proof.
4. **Truthful scope and cost:** the buyer understands that movement, navigation, collision/crowd avoidance and game lifecycle stay host-owned, and the final price leaves an acceptable net after platform/payment/refund/support costs.

A small lawful interview/usability sample could guide whether to continue testing, but would not statistically validate the market. A willingness-to-pay survey is weaker than actual purchase evidence; preorders or paid tests would involve external publication/payment and require separate approval. No outreach or paid experiment is authorized or needed for this internal explanation.

## Recommended current decision

Keep the offer at **hold/no-GO for paid release at the current scope and price hypothesis**. If the owner wants to continue on the current concept, the best next internal product task is a fair, documented integration-effort benchmark against a clear DIY baseline, then refine one buyer-facing scenario and retest it. A positive benchmark would improve the value case but still would not prove demand or authorize a release. Otherwise, re-scope or stop the paid offer rather than label the existing tests as market validation.

## A concrete, no-cost evidence plan that could reverse no-GO

The next internal comparison should answer one narrow question: **does the packaged coordinator measurably reduce a competent Godot developer's work for the same multi-vehicle, capacity, transfer, disruption, and restore requirements?** Use a fresh project, a written acceptance checklist, equivalent starter scenes and requirements, and two independent implementations: the candidate and a competent project-specific baseline. Avoid giving either side hidden scaffolding. Start timing at the same point (blank equivalent project plus the specification) and stop only when each implementation passes the same automated and visual checks.

Record elapsed active setup time, manual integration steps, lines only as descriptive context, failed attempts, defects, recovery from a changed requirement, and what remains host-owned. Repeat with at least one second controller/navigation shape if feasible. Preserve the exact project snapshots, tool versions, commands, raw outputs, and reviewer notes. The existing comparison is not this benchmark: it used known synthetic traces and shared AI-authored adapters, and did not collect comparable integration time. Do not re-label its physics-frame durations as developer time.

Then assess the result against one buyer-facing task: a Godot developer who already has movement/navigation but needs finite-capacity dispatch across multiple services. State the price hypothesis explicitly and obtain lawful, specific buyer evidence that the observed time/risk reduction is worth that price. No outreach, survey, account setup, paid test, publication, or pre-order is authorized by this internal plan; any such step needs separate owner authorization. If the benchmark shows no material improvement, keep no-GO and narrow or stop the offer. If it shows a material improvement, it only earns a renewed Phase 1b review; rights, terms, destination and real-demand evidence still have to pass independently.

This distinction is why the finding is **not “the product is broken” and not “there is no market.”** The software passed its tested technical scope and the category may have buyers. The current evidence does not establish a unique enough buyer outcome or price fit for this particular paid offer.

References: `PHASE1B_INDEPENDENT_COUNTERCHECK_2026-12-01.md`, `PHASE1B_COMPETITION_RECHECK_2026-11-30.md`, and `business_portfolio/results/GDM-002/diy-comparison-2026-11-18.md`. Research verification fields remain `unreviewed`; this note does not advance the phase or change destination, rights or publication gates.
