# GDM-002 Phase 3 destination revalidation

Checked 2026-11-30. This is a local preparation note, not platform acceptance, legal advice, or permission to create accounts, upload, spend, or publish.

## Current state

- Canonical project state: `working_phase_3`; all three Phase 1 research verification fields remain `unreviewed`.
- Local candidate: `work/capacity-aware-npc-transport/install-review-docfix-2026-11-30/`, 27 manifest-listed files. The tested candidate is local, unlicensed, unpublished, and not a release.
- The owner answered “unsure” about authority to license all candidate files and whether the recorded rare callback gaps are acceptable. There is no independent rights evidence. Do not make a rights warranty or attach an operative license.
- No existing submission, listing, seller account, release URL, or prior external effect has been verified in this review.

## Destination checks

| Route | Current official facts | Assessment for GDM-002 |
|---|---|---|
| Godot Asset Store (new store) | The stable FAQ and live store roadmap both say paid assets are not available now; free submissions are allowed and selling is planned. Godot's 2026-05-22 announcement says the store is live and integrated in Godot 4.7. The stable submission guide requires a license matching a repository `LICENSE`/`LICENSE.md` with license text and copyright holder/year. Provider terms require an account, put responsibility on the provider, grant platform and users broad licenses, and require direct customer support/refund handling. | Not an available direct paid destination today. A free edition could be reconsidered only after rights, license compatibility, AI disclosure (if applicable), support, and owner-approved scope are resolved. No submission prepared. |
| itch.io | Official creator docs support paid or pay-what-you-want listings; page creation is free; the creator sets the platform revenue share (0–100%); processors commonly charge USD $0.30 + 2.9%, with possible currency conversion. The payout-mode tax interview may incur a one-time USD $3 tax-identity fee; direct-to-you mode instead makes the connected payment provider the Merchant of Record, with seller/provider tax responsibilities. Terms require the publisher to affirm ownership or sufficient distribution rights and grant service/user licenses. Indexing requires a public page, cover and actual purchase/download/browser-play content, and is not guaranteed. | Candidate direct paid route, not accepted. Rights uncertainty prevents the required rights representation; the seller's tax/payment mode, final license/customer terms and explicit publication approval remain open. No account, listing or upload. |
| Payhip | Official pricing/help checks (2026-11-30) document Free Forever plus 5% platform fee, Canada payment/tax/refund/support conditions and USD $10 prior sales for Marketplace review. A 2026-12-01 terms countercheck found the posted Payhip EUL describes personal/non-commercial use and bars reproduction/distribution, conflicting on its face with GDM-002 commercial game use/modification. The terms page says last updated 2018-02-19; custom override/current applicability remain unverified. | Direct Payhip **on hold**, not accepted, pending written confirmation of current applicable EUL/custom license and qualified review. Marketplace also cannot provide cold-start discovery at zero sales. See PHASE3_PAYHIP_TERMS_COUNTERCHECK_2026-12-01.md; no account, contact, upload or listing. |

These are platform facts, not a destination decision or recommendation. Current creator indexing guidance says itch.io topic discovery is primarily browse/tag-driven; the text body is not used as a topic-search keyword source, and the newly released list is not a dependable marketing plan. A new seller may go through review before indexing; avoid placeholder pages and unrelated tags. These facts materially constrain the existing search-term plan: use a distinctive accurate title and approved metadata, then measure actual impressions/visits rather than promise search reach. Payhip's marketplace requires sales first and so is not a launch-day discovery plan. Further specifics and a bounded proposed campaign are in `work/PHASE1B_RELEASE_MARKETING_RECHECK_2026-11-30.md`.

The older Phase 1 release-plan statements must be reconciled through the required independent Phase 1b verification before any destination is treated as accepted. The Godot Asset Store FAQ is on the `latest` documentation channel; recheck against the then-current stable docs immediately before any future submission.

## Local release readiness

- [x] Current public platform sources reviewed for seller entry, fees, license/rights terms, store eligibility and customer obligations.
- [x] Re-ran exact-current-candidate QA with the current verifier. All 27 manifest file size/hash checks, four bundled examples, and editor plugin discovery passed (5/5) on Godot 4.4.1, 4.5.1 and 4.7.2. Evidence: `work/PHASE3_CANDIDATE_QA_4_4_1_FINAL_2026-11-30.json`, `work/PHASE3_CANDIDATE_QA_4_5_1_FINAL_2026-11-30.json` and `work/PHASE3_CANDIDATE_QA_4_7_2_FINAL_2026-11-30.json`. All use current candidate manifest SHA-256 `09808198bbec4738d6398dec87b0c90a65e329468ccbbac8f025987a93969a40`.
- [x] Updated the verifier with `--appdata` so sandboxed Godot runs can write `user://` data under the project-local cache. Without that isolation, 4.4.1 example runs crashed when Windows denied writes to its normal AppData path; with it, all examples pass. The engine still logs that the root certificate store and an editor help cache cannot be read/written in this sandbox; neither condition caused script/editor checks to fail.
- [x] Phase 2 candidate and test evidence exist locally; the separate compatibility record reports Godot 4.4.1, 4.5.1, 4.7.2 example/install and editor-discovery checks. This is technical compatibility evidence only.
- [x] Obtained the free official Godot 4.5.1 Windows archive from the official Godot GitHub release and verified it against release `SHA512-SUMS.txt` before extraction. Archive SHA-512: `ab84df90ead5a888530faaabe744a27678ef7635068883900174fae37f7fc6178d033b551d88963c7dc2466580915a582bbc79aca97c19085900655761f56a27`; local ignored cache: `business_portfolio/.local/gdm-002-godot-compat/4.5.1/`.
- [ ] Independent Phase 1b verification and accepted destination list.
- [ ] Verified authority/provenance and third-party obligations for every package file; user is unsure.
- [ ] Owner decision on callback timing limitation and performance scope.
- [ ] Final license, copyright holder/year, package inclusion/exclusion, price, refund and support policy.
- [ ] Destination-specific listing metadata, screenshots/demo selection, AI disclosure if applicable, and final candidate hash after all terms are settled.
- [ ] Exact release authorization and any required platform access. Spending and publication remain unauthorized.

## Source ledger

- Godot Asset Store terms — <https://store.godotengine.org/terms/> — official provider/user licenses, account, support, refunds, commission and tax terms; checked 2026-11-30.
- Godot Asset Store submission guide — <https://docs.godotengine.org/en/stable/community/asset_store/submitting_to_asset_store.html> — license file and repository requirements; checked 2026-11-30.
- Godot Asset Store FAQ — <https://docs.godotengine.org/en/latest/community/asset_store/faq.html> — current paid/free status and AI disclosure; latest/unstable docs; checked 2026-11-30.
- Godot Asset Store stable FAQ — <https://docs.godotengine.org/en/stable/community/asset_store/faq.html> — paid option unavailable today, AI disclosure and version submission guidance; checked 2026-11-30.
- Godot Asset Store roadmap — <https://store.godotengine.org/roadmap/> — current beta free-only statement; checked 2026-11-30.
- Godot Asset Store announcement — <https://godotengine.org/article/introducing-the-godot-asset-store/> — dated 2026-05-22 launch, Godot 4.7 integration and successor relationship to old Asset Library; checked 2026-11-30.
- itch.io payments — <https://itch.io/docs/creators/payments> — revenue share and processor details; checked 2026-11-30.
- itch.io pricing — <https://itch.io/docs/creators/pricing> — price/pay-what-you-want mechanics; checked 2026-11-30.
- itch.io terms — <https://itch.io/docs/legal/terms> — publisher rights representation and service/user licenses; checked 2026-11-30.
- itch.io indexing guide — <https://itch.io/docs/creators/getting-indexed> — public-page, cover, actual-content and tag/title discovery requirements; checked 2026-11-30.
- itch.io quality guidelines — <https://itch.io/docs/creators/quality-guidelines> — accurate platform and feature claims, screenshots, metadata and AI Disclosure; checked 2026-11-30.
- Payhip plans and fees — <https://help.payhip.com/article/102-billing-and-upgrading> — Free Forever and paid plan fee schedule; checked 2026-11-30.
- Payhip Stripe and payout info — <https://help.payhip.com/article/65-how-do-i-get-paid> — Canada availability and stated processor fee; checked 2026-11-30.
- Payhip Canada sales tax — <https://help.payhip.com/article/393-canada-sales-tax> — GST/HST/PST and Québec QST statement; checked 2026-11-30.
- Payhip refund policy — <https://help.payhip.com/article/281-refund-request> — seller-managed refund requests; checked 2026-11-30.
- Payhip customer support — <https://help.payhip.com/article/120-how-to-contact-the-seller> — buyers contact the seller; checked 2026-11-30.
- Payhip marketplace eligibility — <https://help.payhip.com/article/307-marketplace> — $10 prior actual sales, store review and product approval; checked 2026-11-30.
- Payhip email consent — <https://help.payhip.com/article/217-email-consent-for-customers> — regional marketing consent options; checked 2026-11-30.
- Payhip affiliates — <https://help.payhip.com/article/95-affiliates> — seller-managed commissions/payouts; checked 2026-11-30.

## External effects

None. No seller accounts, messages, purchases, uploads, submissions, public pages, spending, or publication occurred.

## Official destination-terms recheck — 2026-12-01

Reopened the current official provider pages. The Godot Asset Store roadmap still says the beta accepts only free assets; paid publishing is planned but not currently available. Its stable submission guide requires the repository's `LICENSE`/`LICENSE.md` text and copyright holder/year to match the store license, and makes AI use disclosure mandatory. The provider terms also need specific compatibility review before selecting this route: they grant the Foundation a broad royalty-free license to use, reproduce, distribute, display and perform uploads for platform use/promotion while the provider account exists and for at least a month after termination; users who lawfully access downloads get a perpetual, unlimited license to use, integrate and modify them; additional license terms must be clearly agreed to in writing before users are required to make a financial contribution. The terms place customer support, refund policy and applicable customer-law obligations on the provider and include an IP-related indemnity. These clauses may not fit the owner's intended restriction on standalone redistribution without careful written terms and legal review. This is a risk flag, not a legal incompatibility finding; GDM-002 has no approved license, no proven licensor authority and no store submission.

The current itch.io payments documentation confirms the seller controls its open-revenue-share percentage (0–100%); provider fees are typically about USD $0.30 + 2.9%. Direct-to-you makes the seller Merchant of Record and requires tax identity information directly with connected processors; itch.io Payouts makes itch.io Merchant of Record but requires a tax interview, pays later in USD, and has payout eligibility/maintenance conditions. Neither route changes the owner's separate no-spend/no-publication boundary. Payhip's current Canadian-tax page says it handles GST/HST/PST from July 1, 2026, while a seller may still need to handle QST; tax responsibility remains owner-specific and is not decided here.

The opened itch.io terms add a material license and rights gate: publishers warrant the rights to publish, duplicate and distribute their content; they grant itch.io a worldwide, royalty-free, sublicensable/transferable service and promotional license; users receive a perpetual license to access and use, reproduce, distribute, display and perform content as permitted through service functionality, and retain it after removal. These clauses require a line-by-line review against the desired commercial-game-use/no-standalone-redistribution direction and final license. No compatibility or incompatibility conclusion is made without the full operative customer terms and qualified review. itch.io's current quality guidelines also ask creators to clearly describe automatic/AI generation, use the AI Disclosure section accurately, and explain user value; pages with AI disclosure appear in the AI Assisted browse page. Since this project records AI-assisted code and documentation, the future listing must accurately disclose it if the selected seller account and final file provenance make those rules applicable. A public listing is itself publication and remains unapproved.

Sources reopened 2026-12-01: Godot Asset Store [roadmap](https://store.godotengine.org/roadmap/), [stable submission guide](https://docs.godotengine.org/en/stable/community/asset_store/submitting_to_asset_store.html), and [terms](https://store.godotengine.org/terms/); itch.io [payments and payout modes](https://itch.io/docs/creators/payments), [terms](https://itch.io/docs/legal/terms), [quality guidelines](https://itch.io/docs/creators/quality-guidelines), and [indexing guide](https://itch.io/docs/creators/getting-indexed); Payhip [Canada sales tax](https://help.payhip.com/article/393-canada-sales-tax). Current disposition remains unchanged: no accepted destination, account, upload, publication or customer access.

## Gumroad candidate recheck — 2026-12-01

Gumroad is added as a **possible route for further review**, not an accepted destination. Its current [Terms of Service](https://gumroad.com/terms) §6.7 say a seller-provided end-user license is presented to each buyer in a manner intended to create a binding contract between seller and buyer. Sections 6.5–6.6 separately grant Gumroad rights to promote, resell, facilitate access, and use product documentation/trademarks for those purposes; §6.9 requires the seller to warrant ownership or authority to grant all required rights. §11.2 also requires public-facing contact information and order-fulfillment timelines. The [pricing page](https://gumroad.com/pricing) currently lists no monthly charge, 10% + USD $0.50 per direct/profile-link sale, and 30% for a sale through Discover.

This gives a concrete mechanism for presenting a custom EULA, but does not establish that the intended commercial-game-use/modification/no-standalone-redistribution terms work with every other Gumroad term, applicable law, or the exact buyer flow. In particular, the platform/service licenses and paid-content delivery flow need review against the exact operative customer license; the required public support/contact field has no approved real channel yet. No Gumroad account exists or was opened, no identity or payout details were entered, no product was uploaded, and no fee or publication occurred. Do not infer a legal compatibility conclusion from §6.7 alone.

Rechecked first-party sources 2026-12-01: [Terms of Service](https://gumroad.com/terms) (updated Sep 14, 2026, as displayed; §§6.4–6.9, 11.1–11.2, 13.3–13.4), and [pricing](https://gumroad.com/pricing). Keep Gumroad in the candidate column pending rights, terms, owner contact/support decision, Phase 1b verification, destination acceptance and separate action approval.
