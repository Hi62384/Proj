# GDM-002 temporary-game integration rerun — Godot 4.7.2

Checked 2026-12-01, completed 08:55 UTC. This is a repeat of the local temporary-game integration suite, not final customer-archive verification or an external release.

## Result and reproducibility identifiers

- Result: **42/42 scenarios passed**, exit code 0, using `work/temporary-broad-install-review-game-2026-11-26/run_checks.py` and the existing 42-case fixture.
- Godot: 4.7.2 stable, Windows x86-64 console executable SHA-256 `c8f0a6bc45a19b33541501e57f6f7cd972ab18453743266339d495cbbe846643`.
- Runner SHA-256: `bcba126cb995541ce6b15efbbd53a1ca2b02f3aeb8616e0925e20c534487c300`.
- Temporary project's `project.godot` SHA-256: `60268285f0dfce1933e48fe5515b80301a80f234be4b888b4dff605188e74c38`.
- QA-candidate manifest SHA-256: `09808198bbec4738d6398dec87b0c90a65e329468ccbbac8f025987a93969a40`.
- After the rerun, an independent local hash check confirmed all 12 add-on files in the temporary fixture match both the current candidate and the recorded per-file hashes in `PHASE3_INTEGRATION_RECONFIRM_2026-12-01.json`.
- The harness reported one Windows root-certificate-store warning per Godot invocation. Its configured exception tolerates only that known warning; no scenario reported a script error, other error, missing expected pass marker or nonzero exit.

## Coverage and limits

The 42 cases are the existing suite listed in the runner, including vehicle disruption and restoration, passenger blocking, flexible and multi-junction dispatch, multiple physical vehicles, moving-crowd avoidance and cancellation, seeded/generated layouts, and footprint/endpoint clearance. The tests ran headless on one Windows x86-64 host in a synthetic fixture with isolated temporary Godot user data. This does not establish behavior in arbitrary games, other operating systems or hardware, rendered frame rate, worst-case timing, performance guarantees, or the suitability of the current candidate for distribution. The 27-file candidate remains rights-unverified and is not a customer archive.

## Command

```text
python run_checks.py "C:\\Users\\User1\\Documents\\Downloads\\Proj\\business_portfolio\\.local\\gdm-002-godot-compat\\4.7.2\\Godot_v4.7.2-stable_win64_console.exe"
```

No spend, account setup, contact, upload, publication or push occurred.

## Verification addendum — 2026-12-02 rerun

The 42-case command above was rerun on 2026-12-02 with Godot 4.7.2 stable on the same Windows x86-64 temporary game fixture. All 42 scenarios printed PASS and the runner exited 0. This confirms repeatability for the recorded fixture and engine on this host; all limits above remain. One root-certificate-store warning occurred for each invocation and was the only ignored diagnostic. No release gate or external effect changed.
