# GDM-002 Payhip seller-term countercheck

Checked 2026-12-01 from Payhip's official Terms of Use and linked End User Licence, plus the official digital-product setup help page. This is a bounded document review, not legal advice, a conclusion on enforceability, seller-specific configuration, or platform confirmation.

## Findings

- Payhip Terms of Use §2 say an upload grants Payhip a non-exclusive, royalty-free, worldwide license to reproduce the content and sublicense copies under Payhip's End User Licence.
- §4 requires the seller to warrant full power and authority and that the content does not infringe third-party IP; it also includes an IP indemnity.
- §6 says purchasers are presented with the End User Licence and describes the default terms as solely personal/non-commercial use and prohibiting reproduction or distribution. The linked EUL likewise restricts copying, distribution, publishing, transmitting and resale, subject to listed exceptions.
- The official terms page states “Last updated: 19 February 2018.” This makes current applicability and any later policy or product-specific override uncertain; do not infer that the page alone settles present configuration.
- Payhip's current product setup help documents license keys and product visibility but the checked material does not establish that a seller can replace or override the platform's End User Licence with a custom commercial-game license.

## GDM-002 disposition

The intended customer terms recorded in LICENSE_TERMS_DRAFT_2026-11-26.md allow commercial game use, modification and incorporation/distribution within a game while barring standalone redistribution. The posted Payhip default terms conflict on their face with that intended use. Treat direct Payhip as **on hold** until the current applicable EUL/custom-license mechanism is established in writing and reviewed against final customer wording. Do not conclude legal incompatibility or compatibility from this bounded scan.

This finding does not clear rights/provenance: all 27 candidate files remain `unverified`, and the owner's answer about authority was “unsure.” Payhip remains unaccepted; do not open an account, upload a file, contact the platform or publish without separate owner authorization.

## Sources

- Payhip Terms of Use, §§2, 4, 6; last-updated date shown on page: https://payhip.com/terms
- Linked End User Licence: https://payhip.com/terms/end-user
- Payhip official digital-product setup/help (license keys feature): https://help.payhip.com/article/59-adding-a-digital-product
