# GDM-002 Phase 1b independent countercheck — 2026-12-01

**Disposition: hold / no-GO recommendation for a paid release at the current scope and price hypothesis.** This is an independent evidence review for the owner, not a final owner decision, legal opinion, proof of demand, or authorization for any account, fee, contact, upload, or publication. When first drafted, the 24-file owner-review candidate was preserved locally; the current internal owner-review candidate has 26 manifest entries, including two internal-only terms drafts. See `PHASE3_CURRENT_CANDIDATE_RIGHTS_SCOPE_2026-12-02.json`. The three Phase 1b research-verification fields remain `unreviewed`; this note does not bypass the verification workflow or advance phases.

## Stage 1 — buyer value, substitutes and price

### Product boundary checked

GDM-002 coordinates logical passenger journeys, finite seat reservations, schedules/routes, transfers, disruptions, recovery and validated save snapshots. The optional adapter can connect a host controller to requested movements. The host game supplies actual movement, collision, navigation, crowd behavior, physical boarding/alighting and trusted persistence. The technical package passes broad synthetic integration checks, but has no verified customer use, paid pilot, sales, or willingness-to-pay evidence.

### Current counterevidence

- **NPC Routes 3D, paid 3D close substitute:** its seller page describes a free desktop demo, access-controlled doors, two-floor elevator trips/queues, rerouting and recovery, a preserved-controller adapter, editor validator and live diagnostics. It lists a US$9.99 minimum and tests on Godot 4.6.3/4.7.2 on Windows. The listing does not advertise seat-ledger reservation or recurring multi-vehicle service scheduling, so it is adjacent/partial overlap, not a proven 1:1 replacement. The seller’s feature and compatibility statements were not independently tested. [Seller listing](https://shapita.itch.io/npc-routes-3d).
- **Town Life, paid 2D adjacent substitute:** its purchase page offers a Godot 4.5 add-on/demo for US$4.99 and describes waypoints, crowds, day/night and traffic. The page is a seller description, not a tested package or evidence of sales. It does not describe capacity-aware passenger transfers. [Seller purchase page](https://sh4rkdev.itch.io/town-life-godot/purchase).
- **Free MIT simulation plugins:** a public repository supplies separate NPC daily-routine and strict FIFO restaurant-queue add-ons, demos and tests, with MIT licensing and commercial-game use. It explicitly does not provide movement, navigation or a save system, and combining its APIs is the user's responsibility. This is a real free DIY baseline for schedule/queue pieces, not a complete transit-dispatch replacement. [Repository and README](https://github.com/grgy078033/godot-simulation-plugins).
- **Free transit implementation inside a full project:** the public IsoCity README describes scheduled public-transit routes, seats, passenger queues, transfers, boarding/alighting, rerouting and occupied-bus continuity in a complete city-builder project. This is strong functional counterevidence that those behaviors can be built with Godot, but it is not shown as a standalone add-on and its README notes local-use restrictions for some included assets. The repository did not expose a general-purpose license for all transit code in the inspected page; treat it as a demonstration/reference, not permission to reuse or redistribute. [Project README](https://github.com/DocDamage/IsoCity).
- **Low-friction DIY/framework alternatives:** Godot itself provides navigation, physics and scripting primitives. Pairing those with free schedule/queue components still requires game-specific integration, testing and movement logic. That integration burden is the most plausible GDM-002 advantage, but no buyer evidence establishes that it is worth the proposed CAD79 hypothesis.

### Independent assessment

There is a technically coherent niche: reusable logical capacity-aware dispatch for existing game controllers. Yet the current offer does not move characters or vehicles, while visible substitutes cover physical doors/elevators/rerouting, crowds/traffic, schedules/queues, or a complete transit simulation. The reviewed competitor minimums (US$4.99 and US$9.99) are not a price benchmark for a truly different product. The project record identifies CAD79 as an illustrative, unapproved scenario (and separately records historical USD39–79 research); neither is an approved or validated price. These cheaper visible offers make the existing price hypotheses especially weak. No interviews, paid pilots, sales, conversion data or buyer request for seat-ledger transit scheduling were found. The prior organic NPC-routine discussion is noncommercial anecdote and includes a DIY implementation.

**Recommendation:** do not present the current price as validated and do not proceed to a paid release on the current evidence. Preserve a no-GO or re-scope decision. A future GO would need a buyer-visible demonstration of materially lower integration effort or a specific capacity/dispatch problem that the alternatives do not solve, plus lawful demand evidence. Do not manufacture that evidence through unauthorized outreach or publication.

## Stage 2 — release route, compatibility and terms

### Itch.io — possible, not accepted

Current creator guidance supports direct file upload and accurate project-page details; products containing generative-AI-produced material should use the AI Disclosure controls. The page may be eligible for discovery indexing, but indexing is not guaranteed. Its publisher terms require the publisher to warrant authority to distribute, grant itch.io broad service/promotion rights, and give users a perpetual license to use/reproduce/distribute content through service functionality. How those platform/user rights interact with the intended commercial game-use/modification license and no-standalone-redistribution restriction is unresolved. The route also requires an owner-controlled seller/payment/tax setup; no account or payment configuration was accessed. Sources: [itch.io terms](https://itch.io/docs/legal/terms), [quality guidelines](https://itch.io/docs/creators/quality-guidelines), [payments](https://itch.io/docs/creators/payments), [Search & Browse indexing](https://itch.io/docs/creators/getting-indexed).

### Gumroad — possible EULA mechanism, not accepted

Current terms allow Gumroad to present supplier-provided EULA terms to each buyer as a binding contract and require a supplier warranty of ownership/authority. They also require public-facing contact information and fulfillment timelines, give Gumroad reseller/service rights, and leave refund/chargeback costs and fund-hold risks with the supplier. Posted fees are 10% + US$0.50 for direct/profile sales and 30% for Discover, with no monthly charge stated. EULA presentation is potentially useful for the desired license but does not resolve the scope of Gumroad's own license, consumer rules, the seller's rights warranty, or the owner’s contact/support burden. [Terms](https://gumroad.com/terms), [pricing](https://gumroad.com/pricing).

### Other routes

- Payhip remains on hold: its posted End User Licence conflicts on its face with commercial game use/modification; no written clarification or qualified review was obtained. See `PHASE3_PAYHIP_TERMS_COUNTERCHECK_2026-12-01.md`.
- Godot Asset Library is free-only; it cannot serve the proposed paid listing and its distribution/license terms require separate compatibility review. Do not treat a free upload as satisfying the paid product objective.
- No alternative destination has been accepted. A destination must support the exact customer license, AI disclosure, allowed file formats, buyer delivery, update/refund policy and a CAD0 path without asking for unapproved identity/tax or payment actions.

## Stage 3 — audience, discovery and promotion

- Itch.io's creator documentation describes page completeness and search/browse indexing. A listing could use tested real-scene media, a free demo, supported-engine limits, a precise feature/limitation statement and AI disclosure; discovery eligibility is not guaranteed and no audience/reach or conversion estimate is supported. No live page or demo was made.
- The Godot Forum guidelines prohibit AI-generated content, including code and dialogue, and require moderator contact before advertising outside Showcase/Resources. Because this product and documentation are AI-assisted, keep forum posts, tutorial/code promotion and moderator outreach deferred. [Official guidelines](https://forum.godotengine.org/guidelines).
- Do not reuse competitor text, screenshots, tags or brand. A marketing plan cannot substitute for rights clearance or buyer validation. No outreach, advertising, community post, page, or schedule was created.

## Rights and AI/service terms

The owner stated that Codex created the candidate files; that representation is recorded in `RIGHTS_OWNER_RESPONSE_2026-11-30.md`. OpenAI's individual Terms of Use say the user owns Output and OpenAI assigns its interest to the user to the extent permitted by law, while making the user responsible for rights/permissions in Input; the terms separately say Business Terms govern business accounts. The applicable account terms and any third-party input or employer/client assignment facts remain unverified. See [OpenAI Terms of Use](https://openai.com/policies/terms-of-use/). Do not mark the 27 provenance-matrix entries cleared from the chat statement alone.

## Verification result and release decision

This countercheck adds fresh direct evidence and counterevidence but does **not** complete Phase 1b: paid buyer value and willingness to pay remain unverified, the candidate-price hypothesis is unsupported, no distribution route is accepted, all-file rights/terms are not cleared, and the bounded marketing route is not executable under current authorization. Recommended status is **hold / no-GO for paid release at this scope pending stronger differentiation and verified lawful demand**. Keep the existing owner-review candidate and test evidence unchanged. The owner retains the decision to stop, re-scope or authorize a different research path.

No spend, account creation, identity/tax entry, outreach, archive creation, upload, submission, publication, commit or push occurred.

## Direct listing recheck — 2026-12-01

The live seller page for NPC Routes 3D was opened and rechecked on 2026-12-01. It shows the product as Released, published 2026-11-30 and updated 2026-12-01; the seller lists a US$9.99 minimum, a free desktop demo, door-access and elevator queues, rerouting/recovery, a controller adapter, and Godot 4.6.3/4.7.2 testing on Windows. It also advertises a US$15.99 limited bundle through 2026-12-02 18:00 UTC. Its own page says general NPC avoidance is outside scope, and shows AI-assisted code/documentation disclosure. These are seller claims and posted terms, not an independent package test or proof of sales, reviews or demand. This adds evidence that the closest paid physical-interaction substitute is currently obtainable, while the actual boundary remains: GDM-002 emphasizes logical finite-seat claims, schedules, transfers and validated journey state; the other page emphasizes physical door/elevator movement and routes. The inspected page still does not establish a perfect substitute or whether buyers value GDM-002's narrower logical layer.

Source checked directly: https://shapita.itch.io/npc-routes-3d (listing lines 14–16, 18–37, 40–47 and 48–60). No download, comment, purchase or contact occurred. Preserve the existing hold/no-GO recommendation until buyer evidence demonstrates a material advantage; do not treat this seller page as independent product verification.

## Additional paid-route check — 2026-12-02

A fresh read of official direct-sale sources expanded the Stage 2 route comparison. Ko-fi Shop supports digital software files, automated delivery, and buyer agreement to creator-written terms at checkout, with no listing fee and a stated 5% sales fee. Its Creator Terms also grant Ko-fi and other users a limited license to use, store, copy, distribute and make uploaded content available to third parties; the reviewed text does not define how that grant interacts with a seller's no-standalone-redistribution license. Ko-fi also makes the creator the seller, routes payments through PayPal or Stripe, and leaves refund/dispute and customer-data obligations with the creator. It is a **possible but uncleared** direct-sales candidate, requiring full terms/payment/operational review; no account, listing or seller inquiry occurred.

CodeCanyon's current official overview names JavaScript, PHP, ASP.NET and Java code products; it does not document Godot/GDScript as an accepted product format. Envato's buyer licenses are marketplace-set: an Extended License can cover a paid single end product and prohibits standalone redistribution, but the intended one-project purchase unit is not approved and seller author terms impose warranties/support responsibilities. No official source reviewed here confirms a Godot plugin category; treat CodeCanyon as **not eligible unless Envato confirms it in writing**.

Lemon Squeezy's current official prohibited-products/help page says it no longer accepts new sign-ups and will shut down on 2027-03-31. Exclude it as a durable route for a new seller. Direct sources and details are consolidated in `PHASE3_ADDITIONAL_DESTINATION_REVIEW_2026-12-02.md`.

This new route evidence does not change the Phase 1b disposition. No channel supplies a currently cleared route, and the buyer-value/willingness-to-pay finding remains unverified. The research-verification fields remain `unreviewed`; this note is an evidence addendum, not a verification-status change, GO, or release authorization.


### Ko-fi linked-file scope clarification — 2026-12-02

Ko-fi's official Shop help page says sellers can either upload digital product files or link to files. The linked-file option could host the archive elsewhere, but Ko-fi's current Creator Terms broadly define Creator Content to include content and links created, uploaded, posted, published or displayed through the service, while the specific content-use grant refers to content uploaded. The reviewed official pages do not state whether a Shop's linked product file is covered by that grant or how it relates to creator-written terms accepted at checkout. Therefore external linking is not demonstrated to solve the platform-license conflict. This is an interpretation of an unresolved scope, not a legal conclusion. Sources checked 2026-12-02: [Ko-fi Shop digital products](https://help.ko-fi.com/hc/en-us/articles/360009712917-Ko-fi-Shop-Sell-digital-physical-products), [Ko-fi Terms](https://more.ko-fi.com/terms). No account, external host, seller inquiry, checkout test or listing was created.

This clarification does not change the paid no-GO recommendation or the Phase 1b verification state. Buyer-value evidence, rights/input provenance, destination compatibility and owner approvals remain open.

## Owner input clarification — 2026-12-02

The owner reports that the project prompts were their own words. This narrows prompt-source uncertainty, but does not establish applicable AI-service/account terms, model training/source provenance, repository/fixture lineage or any separate assignments. The current 26-file rights statuses remain unverified; see `RIGHTS_OWNER_CLARIFICATION_2026-12-02.md` and `PHASE3_CURRENT_CANDIDATE_RIGHTS_SCOPE_2026-12-02.json`.
