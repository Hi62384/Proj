# GDM-002 Phase 3 release gate map — current handoff

Checked 2026-11-30 against `docs/PORTFOLIO_MANAGER_WORKFLOW.md`, the canonical GDM-002 record, candidate manifest, local release notes and approval instructions. This map is a status/evidence ledger, not a release authorization.

## Phase meaning and current state

Current workflow is v3: Phase 1 is research, Phase 2 is build/test, Phase 3 is actual release, Phase 4 is initial marketing. The workflow defines Phase 3 as releasing accepted required versions and verifying actual customer access. GDM-002's canonical `project_phase` is `working_phase_3`; Phase 2 was recorded complete with technical and owner-reported manual evidence. The old “six-phase” section and Phase 4/5/6 logs in the body are historical migration content; current checkpoints after “Four-phase workflow migration” use the v3 numbering.

**Phase 3 is not complete.** There is no accepted destination, no final customer archive, no listing/submission, and no verified customer access URL. No publication approval is present. Phase 1 research verification remains `unreviewed` in all three fields.

## Gate ledger

| Gate | Current evidence/status | What closes it |
|---|---|---|
| Phase 2 technical baseline | Exact 27-file QA candidate manifest `09808198bbec4738d6398dec87b0c90a65e329468ccbbac8f025987a93969a40`; all four examples and editor discovery passed on Godot 4.4.1, 4.5.1, 4.5.2, 4.6.3 and 4.7.2. New reports `PHASE3_CANDIDATE_QA_RECONFIRM_4_5_2_2026-12-01.json` and `PHASE3_CANDIDATE_QA_RECONFIRM_4_6_3_2026-12-01.json` supplement the earlier 4.4.1/4.5.1/4.7.2 reports. The temporary integration suite and owner-reported manual check are recorded. | Keep as baseline only; final customer file set still needs its own clean manifest and tests after changes. |
| Current engine lifecycle coverage | Official [Godot release policy](https://docs.godotengine.org/en/stable/about/release_policy.html) lists 4.4 as end-of-life, 4.5 as partially supported, and 4.6/4.7 as supported. The [release archive](https://godotengine.org/download/archive/) lists 4.6.3 and 4.5.2 as latest maintenance versions in their branches; 4.7.2 is the current supported stable branch in the matrix and 4.8 is RC. QA evidence now covers 4.6.3/4.7.2 and 4.5.2. | Before making a release support claim, retest the exact final file set against the then-current supported stable branch and each older version named in final customer terms. Treat 4.4.1/4.5.1 as legacy test evidence only. |
| Phase 1b research prerequisite | `research_verification.phase_1`, `.phase_2`, `.phase_3` all `unreviewed`. The USD $9.99 Smart Elevator page and the NPC Routes 3D USD $9.99 listing are now directly readable. NPC Routes' linked devlog describes two NPCs sharing a destination, badge-gated elevator access, stair rerouting, mid-trip outage recovery and a before/after host integration; the listing describes a free desktop demo, five scenes, door/lift assets and editor diagnostics. These are seller claims, not independently tested behavior; paid packages, full license terms and sales remain unverified. | Reconcile both close substitutes, GDM-002's tested two-vehicle physical-dispatch example, capacity/schedule/transfer/restore scope and the free DIY baseline. Complete the other product, destination and marketing checks; do not force GO or accept a destination without evidence. |
| Candidate rights and provenance | Exact manifest-linked inventory covers 27 files. A repo-wide byte/hash crosswalk found exact tracked GDM-002 product/work copies for 24/27. The remaining API.md, COMPATIBILITY.md and PERFORMANCE.md have close tracked same-name work-folder predecessors (98.48%, 88.89%, 88.89% line-sequence similarity). Details: PHASE3_CANDIDATE_TRACKED_LINEAGE_2026-12-01.json and PHASE3_CANDIDATE_DOC_LINEAGE_2026-12-01.json. All 27 rights statuses remain unverified; owner answers remain unsure. | Documentary ownership/licensing authority and third-party/AI obligations for every file; resolve contributor/employer assignment and any external input. Exact or similar local lineage is not legal rights clearance. |
| Customer package contents | Tested QA candidate includes `LOCAL_REVIEW_ONLY.txt`, `PROVENANCE_DRAFT.md`, `SUPPORT_DRAFT.md`; no customer `LICENSE` file. | Remove internal drafts; add owner-approved customer license/copyright, support scope, notices and correct AI disclosure; produce a new exact manifest. |
| Customer terms/performance | Price, supported commitment, license, updates, refunds, support channel/response and owner callback-timing acceptance remain unset. A new 14-run instrumented diagnostic across Godot 4.4.1/4.5.2/4.6.3/4.7.2 found no interval >100 ms (maximum 34.693 ms), but earlier 4.4.1 gaps of 133.167/240.286 ms remain unexplained. Evidence and limits: `PHASE3_PERFORMANCE_RECHECK_2026-12-01.md`. | Retain both the earlier outliers and subsequent non-reproduction in accurate performance wording; do not claim a fix or performance guarantee. Owner acceptance remains “unsure”; align final customer terms after rights, file set and destination are resolved. |
| Release destination | No destination accepted. itch.io terms need case-specific compatibility review; Payhip direct is on hold after its posted End User Licence was found to describe personal/non-commercial use and restrict reproduction/distribution, conflicting on its face with the intended commercial game license; Godot Asset Store is currently free-only. Gumroad is a new candidate: current terms provide a seller-EULA presentation mechanism intended to create a binding buyer contract, but also require a rights warranty and public contact/fulfillment information and grant platform service rights. | Resolve current applicable customer terms and license compatibility, finish Phase 1b route reconciliation, and select/accept a feasible route. For Gumroad, review §§6.5–6.9 and 11.2 against exact EULA and actual buyer flow, and decide a real public support/contact channel. No account or listing. Payhip remains on hold pending written clarification and review. |
| Final package acceptance | No customer-ready archive exists. The exact QA candidate checks are not final-release verification. | Build only after rights and terms clear; independently verify the final archive hash, install path, examples, supported engine matrix, editor discovery and disclosed limitations. |
| Publication/customer access | No listing or submission URL/ID; user instruction says do not spend or publish without approval. | Separate explicit owner authorization for any account, fee, upload, public listing or submission; then perform and verify actual customer access and record its URL/version. |

## Current authorization boundary

Local research, documentation and private verification may continue at CAD0. No customer distribution archive, seller account, tax identity interview, spending, external message, upload or public post is authorized by this checklist. Phase 3 cannot be marked complete on the basis of local readiness, a manually set phase, or a planned listing.

## Next actions

1. Continue independent Phase 1b evidence reconciliation and keep all approval fields unchanged until their requirements are met.
2. Obtain documentary rights/provenance and resolve customer license/support/performance scope before rebuilding the package.
3. Complete final destination and commercial-term review, then prepare the exact customer archive and repeat its full clean verification.
4. Stop before any public action until explicit owner authorization. After authorized release, verify the live customer route and access, then record the actual URL and evidence.

## Release execution checklist (not authorization)

Use this sequence only after the prerequisites above have been evidenced. The checklist makes the eventual handoff auditable; it does not authorize any external action.

### Private pre-release evidence

- [ ] Record the owner-approved rights disposition for each file in the final candidate, including example-derived code, generated content and third-party inputs; resolve or exclude anything uncleared.
- [ ] Save the final customer license, notices, support/update/refund scope, AI disclosure and limitation wording; confirm the selected destination permits those terms.
- [ ] Record Phase 1b verification and accepted distribution destination with current source evidence; preserve counterevidence and any rejected routes.
- [ ] Build a clean customer candidate that excludes internal review drafts. Record its version, exact file inventory, sizes and SHA-256 values in a regenerated manifest.
- [ ] Verify the archive by extracting it into a fresh Godot project, installing through the documented path, enabling/discovering the plugin, running every shipped example, and checking the supported engine matrix and disclosed timing limitation. Save commands, engine versions, outputs and archive hash.
- [x] Rechecked current Godot lifecycle and added exact-candidate 4.5.2/4.6.3 runs; this supersedes the older-candidate gap, but no final customer file set has been tested.
- [ ] Review listing text and media against the verified candidate and final obligations; ensure no untested performance guarantee, invented compatibility claim, unsupported customer promise or internal-only material appears.

### Explicit owner-approval stop

Before account creation, identity/tax entry, fees, purchase, outreach, upload, submission or public listing, pause and present the concrete destination, exact files/version/hash, final terms and action-specific consequences for the owner's separate approval. If approval is absent, stop at the private candidate and record no external effect.

### Post-approval release evidence

- [ ] Record the exact authorized action and destination, submission/listing identifier, timestamp and resulting live URL; do not infer acceptance from an upload receipt.
- [ ] Open the public customer route and verify that the described version is actually obtainable under the stated terms. Record observed access steps and any review/status caveat.
- [ ] Recompute and compare the served/downloaded archive hash with the approved release manifest; install that obtained archive in a clean project and run the release smoke checks.
- [ ] Save the actual access URL and sanitized evidence in the canonical record/work evidence. Only then assess whether Phase 3 criteria are met and hand off to Phase 4; marketing remains separately unauthorized until approved.


### Phase 3 integration evidence update — 2026-12-01

The same 42-scenario temporary-game runner passed on Godot 4.5.2, 4.6.3 and 4.7.2. The machine-readable report `work/PHASE3_INTEGRATION_RECONFIRM_2026-12-01.json` records the exact fixture/source/engine hashes and confirms all 12 add-on files in the synthetic game match the unchanged 27-file QA candidate. This is one-host synthetic integration evidence only; it does not clear rights, establish broad compatibility, validate an exact future customer archive, or authorize external release.

Updated next actions: (1) resolve file provenance/rights and operative license/support/performance terms; (2) complete independent Phase 1b and accept a feasible destination; (3) only then assemble and test the exact customer file set; (4) stop for separate action-specific approval before spending, account setup, upload, submission or publication.

### Exact-candidate QA rerun — 2026-12-01

The 27-file manifest-driven QA verifier was rerun on Godot 4.7.2: 27/27 manifest entries, four bundled examples and editor plugin discovery all passed. Machine-readable result: `PHASE3_CANDIDATE_QA_RERUN_4_7_2_2026-12-01.json`. This is a fresh rerun of the internal candidate, not final customer-package verification; no release gate changed.


### Phase 1b competitor counterevidence delta — 2026-12-01

At the time this search snapshot was recorded, first-party NPC Routes 3D text showed a USD $9.99 minimum, door/elevator journeys, route recovery, preserved-controller integration, a free desktop demo and five scenes. Direct page opening then returned a cache miss; the later direct listing/devlog review below supersedes that access status. The paid package, actual demo operation, legal terms and sales remain unverified. The seller-described offer materially weakens GDM-002's differentiation/price case. Reconcile the offer with the free DIY baseline and show a buyer-relevant advantage; do not infer rejection or demand from listing text alone. The older QA gap note is also superseded: exact-candidate checks include Godot 4.5.2/4.6.3, and the 42-case integration run passes on 4.5.2/4.6.3/4.7.2. Rights, operative terms, Phase 1b and destination remain open.

#### Direct listing and disruption devlog review — 2026-12-01

The listing is now directly readable through the web source, superseding the earlier cache-miss status. The first-party [NPC Routes 3D listing](https://shapita.itch.io/npc-routes-3d) describes a free desktop demo, access-controlled doors, a two-floor elevator, rerouting, preserved-controller warehouse integration, five scenes, diagnostics, and a USD $9.99 minimum. Its linked [elevator-outage devlog](https://shapita.itch.io/npc-routes-3d/devlog/1820177/what-happens-when-the-elevator-breaks-mid-route-npc-routes-3d) describes a badge-enabled service technician using the elevator while a visitor takes stairs, a simulated lift outage, a waiting rider releasing a request and detouring, a between-floor rider waiting for service restoration, and before/after host-project scripts. These are seller descriptions and examples, not an independent run of the demo or paid ZIP; full buyer license, source quality, sales and customer feedback remain unverified. The listing exposes no public comments in the returned page text.

GDM-002's exact private QA candidate's `examples/mapped_physical_dispatch.gd` independently exercises two one-seat vehicles/services with distinct physical routes and separate passengers; the broader synthetic suite includes multi-vehicle and flexible/multi-junction dispatch cases. This supplies a concrete possible distinction in concurrent multi-service capacity dispatch, alongside journey/transfer/restore state, compared with the seller's described single two-floor lift scenario. It does not prove superior buyer value: GDM-002's example uses fixed scripted routes and game-owned movement; its final package/demo remains less visually complete, and no buyer or sales evidence exists. Keep the value/destination decision open and require a reproducible, buyer-relevant advantage against both the free baseline and the competitor before GO.


### Final exact-candidate verification recheck — 2026-12-01

A fresh clean-project verifier run on standard Godot 4.7.2 passed all 27 manifest hash/size checks, the logical quickstart, physical transfer, cooperative-yield and two-vehicle mapped-dispatch examples, and editor plugin discovery. Machine-readable evidence: `PHASE3_CANDIDATE_QA_FINAL_CHECK_4_7_2_2026-12-01.json`. This reconfirms the private QA candidate only; it is not the final rights-cleared customer file set and does not imply a support commitment or release permission.

### Fresh direct-page counterevidence and community-channel restriction — 2026-12-02

Direct first-party page recheck of NPC Routes 3D shows the single product still at a USD $9.99 minimum and a temporary USD $15.99 bundle with Liftworks Pro through 2026-12-02 18:00 UTC. The demo, scenes, compatibility and feature claims are seller-described, not independently tested, and no sales/demand data was observed. This adds a time-bounded promotion to the presentation/price counterevidence; it does not justify any GDM-002 price or prove buyer demand. The current Godot Forum rule prohibits AI-generated content (including code/dialogue) and requires moderator contact before other advertising beyond Showcase/Resources. GDM-002 forum promotion remains deferred; no contact or post occurred. See dated addenda in `PHASE1B_COMPETITION_RECHECK_2026-11-30.md` and `PHASE1B_RELEASE_MARKETING_RECHECK_2026-11-30.md`. Phase 1b and all owner-dependent rights/customer-term gates remain unresolved.
