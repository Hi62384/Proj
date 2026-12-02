# Phase 3 performance callback recheck — 2026-12-01

This is a private diagnostic follow-up to the earlier 20-passenger timing observations. It does not change the candidate, establish a performance target, resolve the historical outlier, or create a customer-facing guarantee.

## Exact evidence

- QA candidate manifest SHA-256: `09808198bbec4738d6398dec87b0c90a65e329468ccbbac8f025987a93969a40`.
- Temporary project: `temporary-adapter-profile-2026-11-26`; 20 `NavigationAgent3D` passengers, scripted two-platform transfer, headless, one Windows x86-64 host.
- The test fixture contains 11 of 12 add-on files byte-identical to the 27-file QA candidate. The remaining `navigation_adapter.gd` is a timing-instrumented variant (fixture SHA-256 `fff1fa52224d84b238842f41f17f8c465876473e61d5771fc958fb19e3e042b2`; candidate SHA-256 `2b804b3de9ef3d0459d7e2175ea326a83cd7327282b8b3220a8e3544c9bab349`). Removing the profiling wrapper produces byte-for-byte candidate adapter logic. The instrumentation measures adapter physics callback body time and adds overhead, so these adapter timings are diagnostic only.
- Godot executable hashes were rechecked against the prior verified release reports. All 14 scenario runs exited successfully with zero scenario failures. The known Windows root-certificate-store warning appeared in each run and was retained in the raw logs.
- Raw machine-readable report SHA-256: `84ba93bcb65f4adfc7ab6cd86b791982953dc024048269a3310ad69316a73cd5`; report: `PERFORMANCE_REPEAT_2026-12-01/report.json`. Individual stdout/stderr logs are in the same folder.

| Engine | Runs | Failed scenarios | Max observed callback interval (ms) | Intervals >100 ms | Instrumented adapter max (ms) |
|---|---:|---:|---:|---:|---:|
| Godot 4.4.1 | 5 | 0 | 20.850–28.635 | 0 | 2.326–4.016 |
| Godot 4.5.2 | 3 | 0 | 20.878–21.459 | 0 | 2.792–4.927 |
| Godot 4.6.3 | 3 | 0 | 20.836–34.158 | 0 | 2.298–3.348 |
| Godot 4.7.2 | 3 | 0 | 20.867–34.693 | 0 | 2.631–3.365 |

## Interpretation and limits

No interval over 100 ms was reproduced in these 14 repeats; the largest was 34.693 ms. This makes the prior observation less frequent in the available sample, but does not prove it was fixed or cannot recur. Earlier 4.4.1 runs recorded 133.167 ms and 240.286 ms; their cause remains unknown. The old and new measurements were sequential headless runs with uncontrolled host activity and do not establish causality, a worst-case bound, rendered FPS, broad hardware behavior, or add-on-only cost. The adapter timing includes the profiling wrapper. The 4.4.1 engine is end-of-life; 4.5.2 is partially supported, while 4.6.3 and 4.7.2 were supported branches on the check date. No version/platform support promise follows.

The current release wording should report both the historical observations and the subsequent non-reproduction precisely, rather than implying either a fix or a current >100 ms guarantee violation. Owner acceptance of the known limitation remains “unsure”; the factual recheck does not change that answer. Candidate rights, support/license terms, Phase 1b and destination gates remain unchanged.
