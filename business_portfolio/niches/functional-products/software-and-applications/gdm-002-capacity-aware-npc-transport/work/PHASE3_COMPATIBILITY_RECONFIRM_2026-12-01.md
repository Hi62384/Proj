# GDM-002 exact-candidate compatibility reconfirmation

Checked 2026-12-01. This is private QA evidence only. It does not clear rights, approve customer terms, establish broad game compatibility, or authorize distribution.

## Exact candidate

- Candidate: `capacity-aware-npc-transport/install-review-docfix-2026-11-30/`
- `MANIFEST.json` SHA-256: `09808198bbec4738d6398dec87b0c90a65e329468ccbbac8f025987a93969a40`
- Manifest entries: 27; the verifier checked every file size and SHA-256 before running the tests.
- Platform: one Windows x86-64 host.
- Each run executes four candidate examples and checks editor plugin discovery in a clean temporary Godot project.

## Results

| Godot engine | Candidate-file checks | Quickstart | Physical transfer | Cooperative avoidance | Mapped dispatch | Editor plugin discovery | Result report |
|---|---:|---:|---:|---:|---:|---:|---|
| 4.4.1 | 27/27 | Pass | Pass | Pass | Pass | Pass | `PHASE3_CANDIDATE_QA_RECONFIRM_4_4_1_2026-11-30.json` |
| 4.5.1 | 27/27 | Pass | Pass | Pass | Pass | Pass | `PHASE3_CANDIDATE_QA_RECONFIRM_4_5_1_2026-11-30.json` |
| 4.5.2 | 27/27 | Pass | Pass | Pass | Pass | Pass | `PHASE3_CANDIDATE_QA_RECONFIRM_4_5_2_2026-12-01.json` |
| 4.6.3 | 27/27 | Pass | Pass | Pass | Pass | Pass | `PHASE3_CANDIDATE_QA_RECONFIRM_4_6_3_2026-12-01.json` |
| 4.7.2 | 27/27 | Pass | Pass | Pass | Pass | Pass | `PHASE3_CANDIDATE_QA_RECONFIRM_4_7_2_2026-11-30.json` |

Current branch lifecycle was checked against the official [Godot release policy](https://docs.godotengine.org/en/stable/about/release_policy.html) and [release archive](https://godotengine.org/download/archive/): 4.4 is end-of-life, 4.5 is partially supported, and 4.6/4.7 are supported. At this check, 4.5.2 and 4.6.3 are their respective branch maintenance releases, while 4.7.2 is the current tested stable release; 4.8 is at release-candidate stage. The matrix includes both currently supported branches (4.6.3 and 4.7.2), the partial-support 4.5 maintenance version (4.5.2), and legacy 4.4.1. This remains a test record, not a promise to support each version.

## Binary provenance for the new runs

- Godot 4.5.2 Windows x86-64 ZIP downloaded from the [official release download endpoint](https://godotengine.org/download/archive/4.5.2-stable/) and its SHA-512 verified against that official release's `SHA512-SUMS.txt` before extraction. Archive SHA-512: `b21115cf3620438e17959d13946bf9c7dceabb6ff71ed32a68996a21e08615edd2d1a3d25641bb3e260d084b31f500231aa59fcf026a5228bcc20ac4e8bade60`. Extracted executable SHA-256: `446e08f71624052572f96de9031850ba96382ce6752adde38bb955b0a49bed01`.
- Godot 4.6.3 Windows x86-64 ZIP downloaded from the [official release download endpoint](https://godotengine.org/download/archive/4.6.3-stable/) and its SHA-512 verified against that official release's `SHA512-SUMS.txt` before extraction. Archive SHA-512: `d44ea7ef5bab754cacd49d581b6062836b2eea12a82e1d183aebfad9cd8c7db2bd82513337bd657d6d2d5c04d46239c0570b029faf1343e81e8a2fa7b85dd83b`. Extracted executable SHA-256: `63b3b2208819714c9677fbfdd8217c5b7dee8ecf5f383502e826bc9e2227ff5a`.
- The ignored local cache is under `business_portfolio/.local/gdm-002-godot-compat/4.5.2/` and `4.6.3/`; these binaries are test tools, not product deliverables.

## Limits

All runs are local headless example and editor-discovery checks on the same Windows host. They do not test Linux/macOS, arbitrary customer projects, physical-device input, performance guarantees or the documentation drafts. The executable emitted sandbox warnings about reading the Windows root certificate store and saving the global editor help cache; both runs still returned success for all five checks and had no script or parse errors. The tested candidate remains an internal QA bundle with unresolved rights and terms. Any eventual customer file set must receive a new exact manifest and its own clean tests after composition and documentation changes.

No purchase, account, external contact, upload, listing, publication or push occurred.


## Temporary-game integration matrix

A separate 42-scenario synthetic game integration suite was run against the same add-on source files represented in the 27-file QA candidate. All 12 add-on file hashes match the candidate. Godot 4.5.2, 4.6.3 and 4.7.2 each completed 42/42 scenarios with exit code 0. The detailed machine-readable results, fixture hashes and executable identities are in `PHASE3_INTEGRATION_RECONFIRM_2026-12-01.json`.

Coverage includes passenger blocking and demand return, flexible mapped and multi-junction dispatch, multiple physical vehicles, disruption and restoration, moving-crowd avoidance, seeded layouts, footprint and endpoint clearance. Each headless invocation reported the known Windows root-certificate-store warning; the runner excludes only that exact environment warning and fails for other errors or script failures.

Limits: one Windows x86-64 host, one synthetic game, no actual customer project, no Linux/macOS runs and no performance guarantee. This evidence does not validate draft documentation or a future final customer archive.

## Godot 4.8 RC status recheck — 2026-12-01

The official [Godot archive](https://godotengine.org/download/archive/) currently lists 4.8 as RC1, released 2026-11-27; the [RC announcement](https://godotengine.org/article/release-candidate-godot-4-8-rc-1/) describes it as a prerelease and requests community regression testing. The current stable release policy still lists 4.7 as supported and 4.8 as development/unstable. Accordingly, 4.8 RC is not added to the customer's support matrix; this is only a possible exploratory check before stable release.

No 4.8 RC executable was found in the project workspace/cache. An attempt to retrieve the official Windows x86-64 build and official release checksum file from the Godot builds GitHub release failed because the local machine refused the network connection. No binary was obtained and no 4.8 RC test was run. Retest the exact eventual customer file set on 4.8 after a stable release; optionally run this RC only if the verified official binary becomes available without a paid action.

## Fresh 4.7.2 temporary-game integration rerun — 2026-12-01

The 42-case synthetic temporary-game runner was executed again on Godot 4.7.2. All 42 scenarios passed with exit code 0. The runner and project file hashes match the previous recorded integration evidence, and a post-run SHA-256 comparison confirmed all 12 add-on files currently in the fixture still match both the exact QA candidate and the prior report's per-file hashes. The run emitted only the known Windows root-certificate-store warning (one per headless invocation), which the runner explicitly allows; other errors fail the run. Details, command and binary hashes are recorded in `PHASE3_INTEGRATION_RERUN_4_7_2_2026-12-01.md`. This repeats only the temporary integration suite and does not verify a final customer file set or clear release gates.

## Fresh exact-candidate QA rerun — 2026-12-01

The existing manifest-driven verifier was rerun against the exact 27-file private QA candidate on Godot 4.7.2. All 27 manifest entries verified; the quickstart, physical-transfer, cooperative-avoidance and mapped-dispatch examples passed; editor plugin discovery passed. The report is `PHASE3_CANDIDATE_QA_RERUN_4_7_2_2026-12-01.json`. This confirms the local candidate's existing scoped QA on the current tested stable binary; it does not test the separate documentation drafts or any eventual customer file set, and does not clear ownership, licensing, support, destination or publication gates.

## Godot release-policy recheck — 2026-12-02

Opened the official [Godot release policy](https://docs.godotengine.org/en/stable/about/release_policy.html) on 2026-12-02. It currently lists Godot 4.8 (master) as development with a Q4 2026 estimate, 4.7 and 4.6 as supported, 4.5 as partial support, and 4.4 as end-of-life. This confirms that the exact-candidate Godot 4.7.2 tests cover a supported stable branch, while the 4.4.1 test is historical compatibility evidence only. The official [release archive](https://godotengine.org/download/archive/) timed out during this check, so the latest patch number within the 4.7 branch was not independently revalidated. Do not describe 4.7.2 as the newest patch or imply a general support commitment based on this check. Final release-version wording still requires a then-current patch check and exact final-package tests.


## Official archive result delta — 2026-12-02

After the direct archive request timed out, an official-site search result for the [Godot release archive](https://godotengine.org/download/archive/) was checked. It lists 4.7.2-stable (released 2026-08-18) as the current 4.7 patch, with 4.8-rc1 (2026-11-27) as the current 4.8 prerelease. The exact candidate has already passed example/plugin discovery on 4.7.2 and its synthetic integration suite passed 42/42 there on 2026-12-02. No additional engine download or test was needed. This is current version-status evidence, not a compatibility/support promise beyond the exact checks and platform described in prior records.
