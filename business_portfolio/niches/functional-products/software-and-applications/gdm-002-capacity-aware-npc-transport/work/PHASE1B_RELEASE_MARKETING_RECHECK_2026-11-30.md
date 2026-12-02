# Partial Phase 1b release and marketing recheck

Checked 2026-11-30. This is a fresh local preparation note for Phase 1b Stage 2 (release destinations) and Stage 3 (marketing). It does not complete Phase 1b, approve any research-verification field, accept a destination, select price or license, or authorize an account, spend, outreach, upload or publication. All offers, assets and campaign actions below are proposals contingent on unresolved rights and owner decisions.

## Stage 2 — release destination findings

### itch.io — viable paid candidate, not accepted

- The creator FAQ says project pages and uploads can be created without a fee. Open Revenue Sharing lets the seller select a platform share from 0–100%; processor fees still apply. Current creator docs describe typical PayPal/Stripe transaction fees around USD $0.30 + 2.9%, and note currency-conversion or other account fees can apply. The previous CAD79 scenario remains unapproved and must be replaced by a supported currency/price decision after competitor and value review.
- Sellers choose between direct payments and itch.io Payouts. Direct payments make the linked payment provider the Merchant of Record and leave tax/VAT and chargeback responsibilities with the seller/provider; payout mode makes itch.io the Merchant of Record, requires the seller's tax identity interview, handles VAT remittance, pays in USD and may charge a one-time USD $3 tax-identity verification fee. That possible fee is not authorized under CAD0. The mode affects seller identity, payout and tax obligations, and cannot be selected by this review.
- Public listing discovery is conditional: the project must be public and available for purchase, download or browser play, have a cover image, accurate metadata and a real, non-placeholder deliverable. New sellers may be reviewed before indexing. Accurate category/tags can surface in browse; itch.io says text search primarily serves exact-title searches, so description keywords are not a substitute for relevant tags. Devlogs can reach followers and be indexed, but are public posts. Search visibility is not guaranteed; the recently released list is not a reliable discovery plan.
- The dashboard reports views, downloads and purchases. This supports a no-ad funnel review after launch, but no traffic or buyer evidence exists for GDM-002 yet. Do not claim discoverability or conversion in the listing.
- The content quality guidance requires accurate feature/platform representation and relevant tags, recommends screenshots, and has an AI Disclosure field for material produced by generative AI. The exact candidate includes AI-assisted development and still lacks a completed file-level disclosure/rights review; determine accurate disclosure and use cleared real product screenshots only after those gates.
- Product fit: itch.io's ZIP delivery supports a Godot add-on; a first-party demo or sample may help buyers assess integration. However, either requires a rights-cleared deliverable and publication. Current candidate is not distributable. A public `Draft` page is accessible only to the owner/secret-link holders and is not indexed; a truly public page would be publication, so do not create either page without authorization.

### Payhip — viable direct checkout candidate; marketplace is not a first-launch channel

- Payhip's current marketplace help requires at least USD $10 in actual store sales, an account-team review of the store, and approval of each submitted product. It may take 10 days or longer. It is therefore ineligible as initial discovery for a zero-sales launch and must not be listed as an immediate acquisition source. No self-purchase or fabricated transaction is permitted or contemplated.
- A direct Payhip product can deliver ZIP files (up to 5 GB per file according to its help guide), offer a cover and description, and provide a download page. Its Free Forever plan remains a candidate with the previously documented 5% Payhip fee plus payment processor fees. Canada payout, tax handling, refund and support obligations remain in `PHASE3_DESTINATION_REVALIDATION_2026-11-30.md`; no account/payment setup was inspected or changed.
- Payhip supports coupons and mailing-list connections. Mailing lists automatically receive purchasing customers when enabled, with consent handling differing by region; avoid auto-subscription and use explicit opt-in only. Payhip affiliate tools require the seller to approve affiliates and pay commissions themselves; this adds liability and admin work. Defer affiliates and email integrations until actual demand, rights, owner authorization, consent and cost/support implications are known.
- Product fit: downloadable files suit the add-on. Unlike itch.io, the marketplace does not offer a usable cold-start route here because its sales threshold has not been met. Direct Payhip would need a separate, owner-authorized traffic source and measured campaign.

### Godot Asset Store — exclude as paid route for now

- The current official roadmap still says the beta accepts free assets only and paid sales are planned later. It is not a direct paid release path. Free submission may be reconsidered only if the owner chooses a genuinely free, separable sample, rights are cleared, and the required repository license and provider terms are reviewed. Do not place the paid package in a free listing to bypass paid-channel limits.

### Stage 2 decision

Keep itch.io as the only currently viable *candidate* for a no-upfront-fee paid listing; keep Payhip as a direct-checkout fallback only if a separately authorized traffic source and account decision exist; exclude Payhip Marketplace from the initial launch; exclude the Godot Asset Store as a paid route at present. This is a research disposition, not accepted Phase 1b approval. CAD0 means no account identity, payout, tax interview, fee, publication or spending action is authorized.

## Stage 3 — bounded, no-paid-ad marketing plan for later review

### Audience, intent and positioning

- Primary audience hypothesis: Godot 4 project developers already implementing moving NPCs who need scheduled capacity, reservations, multiple services/transfers, save/restore and failure recovery. Intent terms in the existing plan (NPC elevator/transport, capacity/queue, save/restore) are hypotheses, not measured search volume.
- Lead with the verified integration job: coordinate capacity and journey state while the customer's own game keeps movement, navigation, collision and presentation. Do not market this as generic pathfinding, automatic crowd avoidance, a complete vehicle simulation, all-engine support, production-project proof, guaranteed FPS or a collision-free result.
- The new NPC Routes 3D listing materially narrows the claimed differentiation: it advertises doors, queued two-floor elevators, route recovery and a tested Godot package for USD $9.99. GDM-002's broader multi-service/transfer and restore angle is only meaningful if the exact integration and customer workflow are demonstrated; it does not establish a premium or demand. See `PHASE1B_COMPETITION_RECHECK_2026-11-30.md`.

### Minimal campaign proposal (not authorized to execute)

1. **One accurate product page** on the owner-selected paid destination, with a unique descriptive title, supported-version matrix, limitations, license, install steps, support route, clear price and actual package contents. For itch.io, add a cover image, screenshots of the real tested project, the required AI disclosure, suitable category/accurate tags and a useful demo/sample only after rights clearance. The page and package must be ready before going public; no placeholder listing.
2. **One short authentic demo** (about 60–120 seconds) that shows a capacity conflict, reservation/boarding state, transfer or disruption/recovery, plus the actual install and host-game adapter. Use footage from the real tested project, not mockups. Show limits alongside results and do not imply 3D motion or avoidance is performed by the add-on when it is game-owned.
3. **One launch devlog/update post** summarizing a real use case, supported versions and what changed. A later post only follows a meaningful compatibility fix or documented new example. Do not post repetitive updates or unrelated tags. Public posts require separate publication approval.
4. **Community post — deferred and conditional.** The official Godot Forum allows sharing owned Godot projects in Showcase and resources in Resources, but its current guidelines explicitly prohibit posting AI-generated content (including code/text) and advertising AI services. Since this product was developed with AI assistance and file-level authorship remains unresolved, do not post an AI-generated promo, tutorial or code snippet. Any later human-authored post needs clarification from forum moderators about applying the rule to AI-assisted work, rights clearance, and owner authorization before posting or linking a public listing. No community/account has been selected or accessed.
5. **No paid ads, purchased lists, cold email, affiliate commission or new paid tooling.** Keep ad budget CAD0. Reconsider any cash tactic only after owner approval and actual qualified traffic/conversion evidence.

### Measurement and stop rules

- Use only the selected platform's native, privacy-respecting dashboard initially. Record dated page views, qualified downloads/demo activity, purchases, refunds and support hours; calculate conversion from actual denominators. Do not add analytics pixels or email capture without a privacy/consent review and owner approval.
- Review once after the first 14 days *and* at least 50 genuine product-page visits; if 50 visits are not reached in 14 days, report reach as insufficient and do not infer that the product has no demand. If 50 visits produce no purchases, check page access, the demo and setup friction before changing price. After 100 genuine visits without a purchase, pause new content, ads and feature expansion and reassess free substitutes, actual differentiation, price and product scope with the owner. These are proposed decision thresholds, not observed performance or guarantees.
- For itch.io, use page views → downloads/plays → purchases and distinguish the product page from a free demo. For Payhip direct, use page views → checkout/purchases and attribute any external source manually with privacy-safe tags. Payhip Marketplace is excluded from the launch funnel until its USD $10 actual-sales and review gate is independently satisfied.
- Public evidence can undercount private shares or untracked visits; small samples do not establish market size or conversion. Keep actual sales at zero until observed.

## Stage 1/Phase 1b disposition and remaining review

This update completes neither Phase 1b nor a GO decision. The product/value review remains partial: the exact direct competitor's package and sales are uninspected, no buyer interviews or sales are present, CAD79 is unapproved, and file rights/performance decisions remain open. Stage 2 facts narrow but do not accept a release route. Stage 3 is an evidence-bounded draft plan; the Godot Forum AI-content rule narrows a possible community tactic, and no marketing assets are cleared. Keep `research_verification.phase_1`, `.phase_2` and `.phase_3` unchanged as `unreviewed` until full independent verification and required approvals are actually completed.

### Community channel recheck — Godot Forum

The official [Godot Forum guidelines](https://forum.godotengine.org/guidelines), opened 2026-12-01, allow sharing Godot projects in Showcase and resources in Resources, but separately prohibit posting AI-generated content (including code/text) and advertising AI services. The official [welcome topic](https://forum.godotengine.org/t/welcome-to-the-godot-forum/5/1/) states those categories are for sharing useful projects/tools/assets, not questions or discussions. GDM-002 has AI-assisted development and its file-level provenance remains unresolved. Defer this channel; do not post AI-written or AI-generated promotional text, tutorials, or code. A future human-authored post would still require clarification from forum moderators about how their rule applies to AI-assisted work, rights clearance, and owner approval before any post or linked public listing.

## Sources opened 2026-11-30

- [itch.io payments and getting paid](https://itch.io/docs/creators/payments) — current fees, Open Revenue Sharing, payout modes, tax, seller responsibility and payout terms.
- [itch.io creator FAQ](https://itch.io/docs/creators/faq) — free page/upload availability and platform basics.
- [itch.io pricing](https://itch.io/docs/creators/pricing) — minimum-price and pay-what-you-want behavior.
- [itch.io getting indexed](https://itch.io/docs/creators/getting-indexed) — public page, cover, content, indexing, tags/title search and devlogs.
- [itch.io quality guidelines](https://itch.io/docs/creators/quality-guidelines) — accurate platform/feature/tags, AI disclosure and screenshots.
- [Godot Forum Community Guidelines](https://forum.godotengine.org/guidelines) — AI-generated content prohibited; own Godot projects may be shared in Showcase and resources in Resources; checked 2026-12-01.
- [Godot Forum welcome topic](https://forum.godotengine.org/t/welcome-to-the-godot-forum/5/1/) — Showcase and Resources categories are for sharing useful projects/tools/assets; checked 2026-12-01.
- [itch.io first page guide](https://itch.io/docs/creators/getting-started) — page setup and analytics dashboard.
- [Payhip marketplace eligibility](https://help.payhip.com/article/307-marketplace) — USD $10 prior sales, store review, per-product approval and timing.
- [Payhip digital products](https://help.payhip.com/article/59-adding-a-digital-product) — ZIP formats, file size and listing features.
- [Payhip coupons](https://help.payhip.com/article/88-coupons) — discount controls.
- [Payhip mailing lists](https://help.payhip.com/article/90-mailing-lists) — email integration and consent-related behavior.
- [Payhip affiliates](https://help.payhip.com/article/95-affiliates) — approval, tracking and seller-managed payouts.
- [Godot Asset Store roadmap](https://store.godotengine.org/roadmap/) — current beta free-only status and paid feature plans.
- [NPC Routes 3D](https://shapita.itch.io/npc-routes-3d) — indexed competitor offer; direct open still returned a cache miss during the same recheck.


### Phase 1b evidence delta — 2026-12-01

The previously indexed NPC Routes 3D seller offer is now returned with its full listing text in fresh search, although direct page opening still returns a cache miss. It advertises a free desktop demo, elevator/door flows, route recovery, a preserved-controller adapter, five scenes and a USD $9.99 minimum; the package and sales remain unverified. This is adverse product/value/price evidence and means the earlier proposed positioning and CAD79 hypothesis cannot be accepted without deeper reconciliation. See `PHASE1B_COMPETITION_RECHECK_2026-11-30.md` for scope and limits.

The earlier local compatibility paragraph is also superseded by the 2026-12-01 reports: the unchanged review candidate's four examples and plugin discovery pass on 4.5.2 and 4.6.3, and the synthetic 42-case game integration suite passes on 4.5.2, 4.6.3 and 4.7.2. Those tests improve technical evidence but do not clear the customer's release file set, competitor advantage, or support promise. No phase verification field or external-action authorization changes.

## AI metadata precision recheck — 2026-12-01

Reopened itch.io's current [quality guidelines](https://itch.io/docs/creators/quality-guidelines), which say to describe generative/automatic content use accurately and use its AI Disclosure section for material produced by generative AI. Fresh indexed text for the competitor NPC Routes page lists a “No AI” tag while separately showing an AI-assisted disclosure for code, text and asset-generation scripts. This appears inconsistent within the indexed page; the competitor's package and process remain unverified, so no policy conclusion is made. It reinforces that GDM-002 must use its own factual AI disclosure and only accurate tags; the draft already discloses AI-assisted code and documentation and must be rechecked against the final file set and applicable rules.

### Gumroad release-route countercheck — 2026-12-01

Fresh first-party review of Gumroad's [Terms of Service](https://gumroad.com/terms) and [pricing](https://gumroad.com/pricing) identifies a possible paid route that was not in the earlier comparison. Section 6.7 says the seller provides product EULA terms and authorizes Gumroad to present them to each buyer in a manner intended to create a binding contract between seller and buyer. Sections 6.5 and 6.9 separately require an adequate platform/product rights grant and a seller warranty of authority; section 11.2 requires public-facing contact information and fulfillment timelines. Posted pricing is 10% + USD $0.50 for sales via profile/direct links and 30% for Gumroad Discover, with no monthly charge stated on the page.

This is only a route to investigate. It offers a documented EULA presentation mechanism, but the relationship among the buyer EULA, Gumroad's service/product licenses, refunds/disputes, applicable consumer terms and the intended no-standalone-redistribution restriction is not independently resolved. A real public contact/support method is not designated. The route therefore is not accepted and does not cure the rights warranty, owner authority, unresolved Phase 1b GO, final-price, or customer-term gaps. No account, identity/payout information, product page, upload or fee occurred.

Recheck source dates: Gumroad Terms last updated Sep 14, 2026 per page; pricing page opened 2026-12-01. Keep Phase 1b `research_verification.phase_2` unreviewed until the full destination comparison and license compatibility review are independently completed.

## Current direct-page and community-rule delta — 2026-12-02

The NPC Routes 3D first-party page now displays a temporary two-product bundle at USD $15.99 through 2026-12-02 18:00 UTC; its own single-product minimum remains USD $9.99. The page advertises a free desktop demo, door/lift/stairs behavior, five scenes and Godot 4.6.3/4.7.2 setup. These are seller descriptions; actual sales, demand, package operation and comparable scope remain unverified. The short-lived bundle is not a defensible GDM-002 price anchor. Retain the observed single-product minimum as adverse listed-price evidence only.

The current Godot Forum guidelines explicitly prohibit AI-generated posts including code and dialogue and require contacting moderators before other advertising outside Showcase/Resources. Because GDM-002 is AI-assisted and its file-level provenance is unresolved, keep that channel excluded/deferred; do not send a clarification or promotional post without separate authorization. Whether fully human-authored discussion of AI-assisted work is permissible is unresolved.

Checked 2026-12-02 directly at https://shapita.itch.io/npc-routes-3d and https://forum.godotengine.org/guidelines. No contact or publication occurred. This updates market/promotion evidence only; it does not change the unreviewed Phase 1b fields or accept a release destination.

### Organic use-case evidence — 2026-12-02

A direct public discussion and its linked developer diary describe a Godot game's daily NPC routines across unloaded scenes, using per-map grids, JSON schedules, despawn/respawn and catch-up interpolation. Other developers in the thread describe similar work as difficult or something they plan to build. This offers a narrow use-case signal for schedules and cross-scene continuity, and simultaneously shows a free custom implementation. It is not buyer evidence, a paid-addon request, an interview, or willingness to pay. The described map-local routine problem differs from GDM-002's capacity-limited physical vehicle/service dispatch. Keep the audience hypothesis narrow and unverified; do not claim demand for GDM-002 from this discussion. No contact or promotion occurred.
