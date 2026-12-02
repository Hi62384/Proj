# GDM-002 Phase 1b channel and price countercheck

Checked 2026-11-30. Local evidence only. This does not verify Phase 1b, accept a storefront, approve a price, create an account, authorize spending, or authorize publication.

## Current first-party channel checks

- **itch.io:** The current creator payments page says the seller chooses an open revenue share from 0–100%; typical Stripe processing is about USD $0.30 plus 2.9%. Its payout mode makes itch.io Merchant of Record, requires a tax identity interview, pays in USD, and charges a one-time USD $3 tax identity verification fee. Direct-to-you makes the connected payment provider Merchant of Record and leaves tax/VAT responsibility with the seller/provider. No payment mode or seller account was selected. With CAD0 authorized, neither fee nor tax interview is approved. Sources: [payments](https://itch.io/docs/creators/payments), [terms](https://itch.io/docs/legal/terms).
- **Payhip Marketplace:** Its current help page requires at least USD $10 in genuine store sales and account review before individual products can be submitted for approval; approval aims for ten days and can take longer. This is not a cold-start launch route for this zero-sales project. No transaction or submission was made. Source: [Marketplace eligibility](https://help.payhip.com/article/307-marketplace).
- **Godot Asset Store:** Its live roadmap says the beta currently allows free assets only and paid assets are a future rollout. It is not a current paid route. Source: [roadmap](https://store.godotengine.org/roadmap/).

## Price counterevidence (scenario only)

The unapproved CAD $79 hypothesis converts to approximately USD $55.45 using the Bank of Canada's 2026-11-27 daily rate of CAD $1.4247 per USD. The competitor's indexed NPC Routes 3D listing advertises a USD $9.99 minimum. The nominal comparison is about 5.55x. Product scope and quality are not proven equivalent, the competing page/package remains unavailable for direct inspection, and a currency conversion is not a pricing recommendation. This is adverse evidence to reconcile in Phase 1b; CAD $79 remains unapproved and is not to be placed on a listing. Source: [Bank of Canada daily rates](https://www.bankofcanada.ca/rates/exchange/daily-exchange-rates-lookup/?dF=2026-11-13&dT=2026-11-27&lP=lookup_daily_exchange_rates_2017.php&rangeType=dates&rangeValue=1.w&sR=2017-01-01&se=FXUSDCAD).

## Disposition

No first-party channel evidence clears the release gates. The route and price remain undecided; rights, final customer terms and publication approval remain unresolved. Keep all three Phase 1 research verification fields `unreviewed`. No accounts, fees, identity data, sales, upload, listing or publication occurred.

## Payhip EUL compatibility hold — 2026-12-01

Payhip's official [Terms of Use](https://payhip.com/terms) §§2, 4, 6 provide a platform sublicense, seller authority/non-infringement warranty and indemnity, and describe the buyer EUL as personal/non-commercial with reproduction/distribution prohibited. The linked [End User Licence](https://payhip.com/terms/end-user) has corresponding restrictions. The official page says it was last updated 2018-02-19; current applicability and any override/custom-license mechanism are not established by this scan. The checked seller setup help documents license keys but does not establish EUL override. Since intended GDM-002 terms allow commercial game use/modification and incorporation into games, keep direct Payhip **on hold**, not accepted, pending written clarification of current applicable terms and qualified review. This is a face-value conflict/risk, not a legal conclusion. See PHASE3_PAYHIP_TERMS_COUNTERCHECK_2026-12-01.md. No contact, account, upload or publication occurred.

## itch.io terms and payout mechanics recheck — 2026-12-01

I rechecked the first-party [payments guide](https://itch.io/docs/creators/payments), [Terms of Service](https://itch.io/docs/legal/terms), [creator pricing guide](https://itch.io/docs/creators/pricing), and [first-page guide](https://itch.io/docs/creators/getting-started). This narrows the route economics and legal questions but does not accept itch.io or clear the release gates:

- The seller selects a platform revenue share from 0% to 100%. Processor fees remain transaction-dependent; the guide's typical Stripe example is USD $0.30 plus 2.9%. The guide illustrates that a USD $10 payment at 10% share leaves USD $8.41 before any other tax, payout, refund, chargeback or currency effects. This is platform math, not a GDM-002 price or net-income forecast.
- **Direct to you** makes the connected payment provider merchant of record; the seller must connect providers and supply tax identity information to them. The seller is responsible for VAT collection/remittance (with a platform tax-collection option) and chargebacks. This route avoids itch.io's payout-mode tax interview, but shifts material payment/tax handling to the seller/provider. No provider, payment mode or tax workflow is selected.
- **Collected by itch.io (Payouts)** makes itch.io merchant of record and handles VAT remittance, but requires an itch.io tax interview and validated tax information before funds can be paid out. Current guide lists a USD $5 minimum balance and a seven-day transaction wait, allows up to 30 days in some reviews, and describes a one-time USD $3 identity-verification fee. Those identity steps and possible fees remain unauthorized; no account action occurred.
- The first-page guide says buyers who purchase a project can download future files uploaded to the same page, except when the later file's minimum price exceeds what they originally paid. This makes later price increases and update access a customer-terms decision; price/version policy is not approved.
- The platform terms say publishers retain ownership but warrant they hold sufficient rights and grant itch.io a broad, non-exclusive, royalty-free, sublicensable and transferable service/promotion license. Users receive a perpetual license to access and use content as permitted through service functionality. The precise interaction between those platform grants and the desired commercial-game/modification/no-standalone-redistribution license is not resolved here; seek qualified review of the final wording and actual buyer access path. The seller must not rely on this summary as a legal conclusion.
- Creator docs support direct project file uploads and separate free-demo uploads, so the technical delivery shape can accommodate a Godot add-on and optional demo. A public page, demo upload, seller account, or acceptance of terms is still an external/public action and remains unauthorized.

**Disposition:** keep itch.io as the leading *research candidate* because the posted payment/share model has no stated monthly platform fee and creator docs support downloadable files; do not mark it accepted. No customer license exists, no seller contact/support channel is approved, the platform/user license interaction needs review, and payment/tax mode has owner-specific consequences. Rights and Phase 1b verification remain unresolved. No account, tax identity, fee, upload, page, purchase or publication occurred.

### Exact itch.io license and route questions still open

The current [Terms of Service §4](https://itch.io/docs/legal/terms) (opened 2026-12-01) say publishers warrant their rights to publish, duplicate and distribute; publishers retain ownership while granting itch.io a broad, non-exclusive, royalty-free, sublicensable and transferable service/promotion license; users receive a perpetual license to access and use content as permitted through service functionality, including after removal. The [page guide](https://itch.io/docs/creators/getting-started) says buyer copies remain in the purchase library and buyers can download later uploads unless the new file's minimum price is higher than their original payment.

Before accepting this route, qualified review of the final proposed license and buyer path should answer:

1. Does the platform's perpetual user grant, including its stated use/reproduction/distribution verbs qualified by service functionality, allow an itch buyer to incorporate and modify the add-on in a commercial game while still restricting standalone add-on redistribution? What exactly may the buyer share with employees/contractors or in public game source repositories?
2. Does the platform's publisher license to itch.io cover the intended support-demo material, and can it be terminated for removed content as the terms state while buyers' perpetual copy-license remains in effect? What rights are needed for screenshots, videos and a public demo if those are later used?
3. Is the intended no-standalone-redistribution clause presented to buyers in a sufficiently clear, durable way alongside the platform's download functionality, and is any separate customer EULA field or uploaded license required?
4. Which payout mode, merchant-of-record, provider, currency, seller tax identity and VAT/chargeback responsibilities would actually apply to the owner's jurisdiction and circumstances? The online docs explain options but cannot answer owner-specific eligibility or tax treatment; no personal/financial data was sought or entered.
5. What initial and later minimum price, update-access policy, refund language, and support contact should be stated? Existing buyers may not access a later file whose minimum exceeds their original payment. No price or service promise is approved.

Until these questions are answered from the actual customer wording and destination setup, record itch.io as a researched candidate only. No action on the site is authorized by this analysis.

### Sources re-opened directly on 2026-12-01

- [itch.io Terms of Service](https://itch.io/docs/legal/terms), especially §§2 and 4 (publisher age/authority and rights warranties; platform and user licenses), §§8–10 (transactions, refunds and unclaimed earnings), and §§13, 16–18 (termination, indemnity, assignment and amendments).
- [itch.io payments guide](https://itch.io/docs/creators/payments), including the payout table, USD $5 minimum, seven-day transaction wait, tax interview/validation and USD $3 identity fee for Payouts mode, and Direct-to-you tax/VAT responsibility.
- [itch.io first-page guide](https://itch.io/docs/creators/getting-started), including direct upload, downloadable zip, page privacy/publication, contact-information and post-purchase update behavior.
- [itch.io pricing guide](https://itch.io/docs/creators/pricing), for seller-controlled minimum price and payment options.
