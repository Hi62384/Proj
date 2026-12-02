# Compatibility evidence — internal draft

**INTERNAL DRAFT — NOT A CUSTOMER SUPPORT COMMITMENT.** These local checks are bounded observations, not a promise that the add-on works with every game or platform.

## Exact owner-review candidate

The current candidate manifest contains 26 entries: 24 add-on, example and product-document files, plus internal `LICENSE_DRAFT.md` and `SUPPORT_DRAFT.md`. Its exact manifest/hash and clean-project example/plugin checks passed on one Windows x86-64 host with:

| Godot version | Manifest entries verified | Bundled examples | Editor plugin discovery |
|---|---:|---:|---|
| 4.4.1 | 26/26 | 4/4 | Pass |
| 4.5.1 | 26/26 | 4/4 | Pass |
| 4.5.2 | 26/26 | 4/4 | Pass |
| 4.6.3 | 26/26 | 4/4 | Pass |
| 4.7.2 | 26/26 | 4/4 | Pass |

Evidence: `PHASE3_OWNER_REVIEW_CANDIDATE_UPDATED_COMPATIBILITY_2026-12-01.json` and its five per-version JSON reports. The 26 entries include internal drafts; hash verification establishes file identity/presence, not customer approval, editorial correctness, rights or compatibility with arbitrary projects. These runs execute the four examples and editor plugin discovery in clean temporary Godot projects; they are headless, not rendered or cross-platform acceptance.

## Temporary-game integration

A separate synthetic temporary game passed all 42 integration scenarios on Godot 4.5.2, 4.6.3 and 4.7.2. The 4.7.2 suite was repeated on 2026-12-02 and again passed 42/42. The 12 add-on files in the integration fixture match the recorded candidate files by hash. Evidence: `PHASE3_INTEGRATION_RECONFIRM_2026-12-01.json`, `PHASE3_INTEGRATION_RERUN_4_7_2_2026-12-01.md`, and `PHASE3_INTEGRATION_CURRENT_FIXTURE_HASH_CHECK_2026-12-02.json`.

The temporary game is synthetic and runs on one Windows x86-64 host. Its vehicle movement, crowd avoidance and physics belong to the fixture; these results are not arbitrary-game, production-workload or performance guarantees. Headless runs report a root-certificate-store warning from this environment; the harness tolerates only that known warning and fails on script errors or other unexpected errors.

## Current engine lifecycle (checked 2026-12-02)

The official [release policy](https://docs.godotengine.org/en/stable/about/release_policy.html) lists 4.7 and 4.6 as supported branches, 4.5 as partial support, and 4.4 as end-of-life. The official [release archive](https://godotengine.org/download/archive/) lists Godot 4.7.2 as the current stable 4.7 patch and 4.8-rc1 as a prerelease. The candidate's 4.7.2 checks therefore cover the current stable patch, while its 4.4.1 result is historical compatibility evidence only. This is not an approved customer support promise. Recheck the archive and retest the exact final customer files on the then-current stable patch before publishing version claims.

## Unverified compatibility and release scope

Linux, macOS, ARM, other renderers, custom engine builds, physical-device input, screen readers and independently developed commercial games have not been established by this evidence. No performance envelope, passenger capacity, frame-rate target, support period or response guarantee has been approved. The candidate is unpublished, its terms are drafts, and no final customer archive has been tested or authorized.
