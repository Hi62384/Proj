# GDM-002 customer package composition review — local draft only

Checked 2026-11-30. This document reviews the exact Godot QA candidate; it does not create a customer archive, clear rights, select a license, or authorize distribution.

## Candidate identity and audit scope

- QA candidate: `capacity-aware-npc-transport/install-review-docfix-2026-11-30/`
- Candidate `MANIFEST.json` SHA-256: `09808198bbec4738d6398dec87b0c90a65e329468ccbbac8f025987a93969a40`
- Manifest entries: 27; all 27 file hashes and byte lengths were independently checked against disk and all three exact-candidate Godot reports reference this manifest digest.
- A separate exact-hash comparison against 829 Git-tracked paths under `products/game-tools/capacity-aware-npc-transport/` found six candidate files with tracked byte-identical copies (five add-on files and the support draft). This is local source-lineage evidence only; it does not establish authorship, rights, license or permission.
- Interpretation: this is an unpublished **review/QA candidate**, not a customer-ready release. Passing engine checks does not make its composition, license, rights or support promises ready for distribution.

## Provisional internal-file exclusions

The following three manifest-listed files are internal review drafts and should not ship in a future customer package in their current form:

| File | Reason to exclude from customer archive |
|---|---|
| `LOCAL_REVIEW_ONLY.txt` | Explicitly labels the candidate as review-only; unsuitable as customer documentation. |
| `PROVENANCE_DRAFT.md` | Internal, incomplete source/rights inventory; contains unresolved license and provenance statements. It is not a customer license or public attribution statement. |
| `SUPPORT_DRAFT.md` | Explicitly says support channel, response times and terms are not established; it must not be presented as a support promise. |

These are provisional composition decisions only. The remaining 24 files are **not** thereby rights-cleared or approved for release.

## Retained-doc cleanup required before any customer candidate

A fresh manifest-driven text scan found that removing the three internal drafts is insufficient. Five retained documents contain local-review framing, stale development-history details or unresolved customer-facing language and must be rewritten/reviewed before regenerating a final manifest:

| File | Current issue | Required private revision before final package review |
|---|---|---|
| `README.md` | Calls itself a local review, says support/provenance drafts exist, and says the copy has no approved license and is unauthorized for distribution. | Rewrite as concise product/install overview based only on the exact final feature set; remove QA-only wording and references to omitted internal drafts. Add final license and support references only after those terms are approved. |
| `INSTALLATION.md` | Opening labels the material unpublished/unlicensed and local-evaluation-only. | Replace with clear customer install/enable/example/uninstall steps; retain safety and host-game responsibility limits, but remove review status after the applicable license is actually selected. |
| `API.md` | Opening calls the software an unpublished local prototype and describes which broader development files are omitted. | Remove internal provenance/release state and keep only stable API, thread-safety and shipped-example scope that matches the final manifest. |
| `COMPATIBILITY.md` | Mixes historical test rounds, unlicensed-review wording and stale statements about physical-device/editor acceptance still being open. | Reconcile against the final accepted test matrix and bounded owner-reported check; publish only exact verified versions/platforms and remove superseded chronology or unverified support commitments. |
| `PERFORMANCE.md` | Opens by saying the review is unlicensed/not approved for distribution and closes with unresolved support terms. | Preserve factual workload/timing limitations and profile-your-game guidance; remove internal release-status language and align any support statement with approved terms. |

These are observed text defects, not approval to alter the QA candidate or create a customer archive. The exact reviewed candidate's current manifest and QA evidence will become stale if any file changes; the revised set needs new hashes and final-artifact verification after the rights and terms gates clear.

## Separate private documentation working copy

To make the identified revisions concrete without changing the hash-verified QA candidate, five revised product-document drafts are in `work/RELEASE_DOCS_DRAFT_2026-12-01/`. They use current candidate features, the exact manifest-linked engine/example matrix and the observed performance limitations. `SUPPORT.md` is an owner decision template, not a customer policy; `DRAFT_STATUS.md` is an internal control note. Neither may ship. All files remain internal/unapproved; unresolved license, copyright, support and final release fields remain pending. This folder is neither a customer package nor an archive and has not been included in the candidate's Godot QA runs. Any selected drafts must be reconciled against rights-cleared source, then tested as part of a new exact final file set.

## Mandatory additions or replacements before any final archive

- Owner-selected, reviewed customer license and any platform-required license/copyright file; the current candidate contains no `LICENSE` file and no copyright holder/year has been authorized.
- Final customer support/update/refund terms, with a real support channel and response scope, or an explicit no-support policy if the chosen destination permits it.
- Accurate AI disclosure for the documented AI-assisted code and documentation work, checked against the exact final file set and the selected platform's current fields/rules. The exact 27-file QA manifest contains code, text, configuration and documentation files but no image, sound or model files; recheck this if the file set changes.
- Third-party attribution/notices based on verified file-level origin, permissions and the selected platform's current requirements. AI disclosure does not substitute for source/rights clearance; all 27 current rights statuses remain `unverified`.
- A versioned release manifest rebuilt from the exact final customer files after all text/terms changes, followed by clean install, example and compatibility verification against that final manifest.
- Approved feature/limitation copy, screenshots/demo captured from the final reviewed release, supported-engine/OS statement, and destination-specific metadata.

No final file inclusion/exclusion can repair unknown ownership. The current rights matrix marks all 27 files `unverified`; documentary authority and third-party/AI review remain prerequisites. Exact matches to tracked repository copies do not alter that rights status. Do not build or label an archive distributable until those gates clear. Do not create an account, upload, spend or publish without separate owner approval.

## Current disposition

The exact 27-file candidate is suitable only for the recorded private QA/review checks. Remove the three internal drafts from any future customer candidate, add the owner-approved legal/support materials, review every remaining file's rights, then regenerate and retest a new manifest. No customer package exists and no external effect occurred.


## Embedded notice scan addendum — 2026-12-01

The exact 27-file candidate was scanned for copyright/SPDX/license, named-author, AI, third-party, and adapted/derived-source notices. Results are in `PHASE3_CANDIDATE_NOTICE_SCAN_2026-12-01.json` (SHA-256 `175a7d712b912f873856a7e53731fc92d50d393bf769aebb5a1600256f729179`). The code/examples contain no matched explicit copyright/license or named-human-author syntax; `plugin.cfg` says `author="GDM-002"`, a project label. `PROVENANCE_DRAFT.md` describes the examples as adapted from this project's temporary fixtures. This narrow text scan does not establish originality or rights, and all 27 files remain unverified. The three internal review/provenance/support notices remain unsuitable for a customer archive; existing exclusions are unchanged.

## Documentation predecessor comparison — 2026-12-01

The three retained candidate documents without an exact tracked byte match were compared line-by-line to every tracked same-basename repository file. Closest GDM-002 work-folder predecessors scored 98.48% for API.md, 88.89% for COMPATIBILITY.md and 88.89% for PERFORMANCE.md. Details and exact hashes are in PHASE3_CANDIDATE_DOC_LINEAGE_2026-12-01.json. This suggests local editing lineage, but is not an authorship or rights determination. The docs remain internal review material and still require fact/terms cleanup before any final package.

## Private-reference cleanup in product-document drafts — 2026-12-01

Removed relative links to private `work/` QA reports from the README, compatibility and performance drafts, and removed the private candidate folder name and manifest hash from the README/compatibility copy. Kept the bounded test and callback-timing summaries, one-host/synthetic limitations, and visible `INTERNAL DRAFT` warnings. A local audit of all five product-document drafts found no private evidence paths or exact candidate identifiers, no broken local Markdown links, and no trailing whitespace; the machine-readable result is `PHASE3_DRAFT_PRIVATE_REFERENCE_AUDIT_2026-12-01.json`. These drafts remain untested as a package, unapproved and excluded from any customer archive; no rights or release gate changed.

## Owner review candidate assembled and tested — 2026-12-01

At the owner's instruction (“you created all of them. create the candidate files yourself”), assembled `work/owner-review-candidate-2026-12-01/` as a local review copy. It contains 24 product files: the 12 add-on files and 7 examples copied byte-for-byte from the exact QA candidate, plus five current documentation drafts. The three internal QA/provenance/support drafts were omitted. `CANDIDATE_STATUS.md` and `MANIFEST.json` clearly mark the copy unpublished and owner-review-only; the status note is not included in the 24-file product manifest.

A manifest/hash audit passed all 24 files, confirmed all source and draft comparisons, and confirmed the three internal files are excluded. A fresh clean Godot 4.7.2 exact-candidate run verified all 24 manifest entries, all four bundled examples, and editor plugin discovery (5/5 checks passed). Machine-readable evidence: `PHASE3_OWNER_REVIEW_CANDIDATE_AUDIT_2026-12-01.json` and `PHASE3_OWNER_REVIEW_CANDIDATE_GODOT_QA_2026-12-01.json`.

This advances the local candidate assembly and testing only. It does not make the drafts customer-ready: they retain internal-draft notices; no operative LICENSE, finalized support terms, final disclosure/notice set or destination-specific terms are present. The owner statement is recorded in `RIGHTS_OWNER_RESPONSE_2026-11-30.md` as an owner representation, not independent verification of service terms, input rights or assignment. The existing 27-file QA provenance matrix has not been changed to “cleared.” No archive was created and no external release action was taken.

## Repository validation — 2026-12-01

After assembling and testing the owner-review candidate, the full repository suite passed: 108 tests, 2 skipped. Two test-harness text reads were made explicitly UTF-8 after the default Windows encoding run exposed the portability issue. Browser build and `--check` passed (5 projects, 77 niche nodes, 140 source records); commercial checks passed (5 records); `git diff --check` passed with line-ending notices only. These repository checks do not change the candidate's unpublished status or resolve release gates.

## Exact owner-review candidate compatibility matrix — 2026-12-01

The assembled 24-file owner-review candidate was run through the manifest-driven clean-project verifier on Godot 4.4.1, 4.5.1, 4.5.2, 4.6.3 and 4.7.2. Each run verified 24 manifest entries, four examples and editor plugin discovery; all 25 example/plugin checks passed. Per-version reports and report hashes are in `PHASE3_OWNER_REVIEW_CANDIDATE_COMPATIBILITY_2026-12-01.json`. This is one Windows x86-64 host and headless behavior only. It does not turn the internal documentation drafts into approved customer copy or clear rights/destination/release gates.

## Phase 1b counterevidence update — 2026-12-01

A fresh independent review is recorded in `PHASE1B_INDEPENDENT_COUNTERCHECK_2026-12-01.md`. It adds the US$4.99 Town Life NPC/crowd/traffic offer, US$9.99 NPC Routes 3D door/elevator/rerouting offer, free MIT schedule and queue plugins, and a full-project transit reference with seats/transfers/rerouting. Their scopes and rights limits are explicitly distinguished; none is claimed as a perfect drop-in replacement. With no verified buyer/willingness-to-pay evidence, the report recommends hold/no-GO at the current scope and price hypotheses. It also rechecks current first-party release and promotion terms. This is an independent recommendation only; research verification remains unreviewed, no owner decision or release permission is inferred, and the customer candidate remains unpublished.
