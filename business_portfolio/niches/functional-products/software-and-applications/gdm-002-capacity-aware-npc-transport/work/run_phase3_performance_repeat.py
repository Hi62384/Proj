"""Repeat the existing GDM-002 navigation/adapter timing diagnostic.

This is a private diagnostic helper, not part of the add-on or release candidate.
It runs the unchanged synthetic fixture sequentially and records raw logs plus
measurements. It does not assert a performance guarantee.
"""

from __future__ import annotations

import hashlib
import argparse
import json
import os
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path


ROOT = Path(__file__).resolve().parents[6]
WORK = ROOT / "business_portfolio/niches/digital-products/game-development-marketplaces/gdm-002-capacity-aware-npc-transport/work"
FIXTURE = WORK / "temporary-adapter-profile-2026-11-26"
SCRIPT = FIXTURE / "diagnose_navigation_intervals.gd"
CANDIDATE = WORK / "capacity-aware-npc-transport/install-review-docfix-2026-11-30"
OUT = WORK / "PERFORMANCE_REPEAT_2026-12-01"
ENGINES = {
    "4.4.1": (
        ROOT / "business_portfolio/.local/gdm-002-godot-compat/4.4.1/Godot_v4.4.1-stable_win64_console.exe",
        "239e9d89c02c8e20f3a599da4b3efab2760b240daa889dd754e2fc2bcd8d0c7d",
    ),
    "4.5.2": (
        ROOT / "business_portfolio/.local/gdm-002-godot-compat/4.5.2/extracted/Godot_v4.5.2-stable_win64_console.exe",
        "446e08f71624052572f96de9031850ba96382ce6752adde38bb955b0a49bed01",
    ),
    "4.6.3": (
        ROOT / "business_portfolio/.local/gdm-002-godot-compat/4.6.3/extracted/Godot_v4.6.3-stable_win64_console.exe",
        "63b3b2208819714c9677fbfdd8217c5b7dee8ecf5f383502e826bc9e2227ff5a",
    ),
    "4.7.2": (
        ROOT / "business_portfolio/.local/gdm-002-godot-compat/4.7.2/Godot_v4.7.2-stable_win64_console.exe",
        "c8f0a6bc45a19b33541501e57f6f7cd972ab18453743266339d495cbbe846643",
    ),
}
DEFAULT_REPEATS = 3


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def addon_hashes(folder: Path) -> dict[str, str]:
    addon_root = folder / "addons/transit_coordinator"
    return {
        p.relative_to(addon_root).as_posix(): sha256(p)
        for p in sorted(addon_root.rglob("*"))
        if p.is_file()
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--versions", nargs="+", choices=sorted(ENGINES), default=["4.5.2", "4.6.3", "4.7.2"])
    parser.add_argument("--repeats", type=int, default=DEFAULT_REPEATS)
    args = parser.parse_args()
    if args.repeats < 1 or args.repeats > 10:
        raise SystemExit("--repeats must be between 1 and 10")
    if not FIXTURE.is_dir() or not SCRIPT.is_file():
        raise SystemExit(f"Missing fixture/script: {FIXTURE}")
    candidate_hashes = addon_hashes(CANDIDATE)
    fixture_hashes = addon_hashes(FIXTURE)
    differing = [name for name in candidate_hashes if candidate_hashes[name] != fixture_hashes.get(name)]
    profiler = FIXTURE / "addons/transit_coordinator/navigation_adapter.gd"
    candidate_adapter = CANDIDATE / "addons/transit_coordinator/navigation_adapter.gd"
    instrumentation = """var _profile_max_usec := 0
var _profile_total_usec := 0
var _profile_calls := 0
var _profile_over_10ms := 0
func _physics_process(delta: float) -> void:
	var before := Time.get_ticks_usec()
	_profiled_physics_process(delta)
	var duration := Time.get_ticks_usec() - before
	_profile_max_usec = maxi(_profile_max_usec, duration)
	_profile_total_usec += duration
	_profile_calls += 1
	if duration >= 10000: _profile_over_10ms += 1
func _profiled_physics_process(delta: float) -> void:
"""
    profiled_source = profiler.read_text(encoding="utf-8")
    normalized_source = profiled_source.replace(instrumentation, "func _physics_process(delta: float) -> void:\n", 1)
    if (
        len(candidate_hashes) != 12
        or len(differing) != 1
        or differing[0] != "navigation_adapter.gd"
        or fixture_hashes.get("navigation_adapter.gd") != "fff1fa52224d84b238842f41f17f8c465876473e61d5771fc958fb19e3e042b2"
        or candidate_hashes.get("navigation_adapter.gd") != "2b804b3de9ef3d0459d7e2175ea326a83cd7327282b8b3220a8e3544c9bab349"
        or normalized_source != candidate_adapter.read_text(encoding="utf-8")
    ):
        raise SystemExit("Fixture differs from candidate beyond the known adapter-only profiler wrapper")

    OUT.mkdir(parents=True, exist_ok=True)
    report = {
        "status": "local_diagnostic_only",
        "checked_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "fixture": str(FIXTURE.relative_to(ROOT)).replace("\\", "/"),
        "script_sha256": sha256(SCRIPT),
        "project_sha256": sha256(FIXTURE / "project.godot"),
        "candidate_manifest_sha256": sha256(CANDIDATE / "MANIFEST.json"),
        "addon_files_exact_match": 11,
        "adapter_logic_match_after_removing_profiler_wrapper": True,
        "profiler_only_adapter_sha256": fixture_hashes["navigation_adapter.gd"],
        "candidate_adapter_sha256": candidate_hashes["navigation_adapter.gd"],
        "candidate_addon_hashes": candidate_hashes,
        "requested_run_counts": {},
        "run_scope": "20 NavigationAgent3D CharacterBody3D passengers in a scripted two-platform collision scene; headless; one Windows x86-64 host; sequential runs",
        "limitations": [
            "Wall-clock callback intervals include OS and host scheduling; CPU/host activity is not controlled.",
            "Godot physics monitor values are coarse and may repeat; this is not rendered FPS or an isolated benchmark.",
            "Adapter profile counters cover only measured adapter calls, not total game or engine cost.",
            "Repeated clean runs cannot establish a worst-case bound or performance guarantee.",
            "The diagnostic uses an internal synthetic fixture, not a customer project or final customer package.",
        ],
        "engine_runs": [],
        "external_effects": [],
    }
    report_path = OUT / "report.json"
    if report_path.exists():
        previous = json.loads(report_path.read_text(encoding="utf-8"))
        if (
            previous.get("candidate_manifest_sha256") != report["candidate_manifest_sha256"]
            or previous.get("candidate_addon_hashes") != report["candidate_addon_hashes"]
            or previous.get("script_sha256") != report["script_sha256"]
        ):
            raise SystemExit("Existing report is for a different candidate, fixture or diagnostic script")
        report = previous
        report["rechecks"] = report.get("rechecks", [])
        report["requested_run_counts"] = report.get("requested_run_counts", {})
    report["rechecks"].append(
        {
            "checked_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "versions": args.versions,
            "repeats_per_version": args.repeats,
            "runner_sha256": sha256(Path(__file__)),
        }
    )

    for version in args.versions:
        exe, expected_hash = ENGINES[version]
        actual_hash = sha256(exe)
        if actual_hash != expected_hash:
            raise SystemExit(f"Godot {version} executable hash mismatch: {actual_hash}")
        existing_runs = [r["run"] for r in report["engine_runs"] if r["godot_version"] == version]
        start_run = max(existing_runs, default=0)
        report["requested_run_counts"][version] = report["requested_run_counts"].get(version, 0) + args.repeats
        for offset in range(1, args.repeats + 1):
            run_no = start_run + offset
            appdata = ROOT / f"business_portfolio/.local/gdm002-performance-repeat-appdata/{version}/run-{run_no:02d}"
            appdata.mkdir(parents=True, exist_ok=True)
            env = os.environ.copy()
            env["APPDATA"] = str(appdata)
            cmd = [str(exe), "--headless", "--path", str(FIXTURE), "--script", "res://diagnose_navigation_intervals.gd"]
            proc = subprocess.run(cmd, cwd=ROOT, env=env, capture_output=True, text=True, timeout=90)
            stdout = proc.stdout or ""
            stderr = proc.stderr or ""
            log_path = OUT / f"godot-{version}-run-{run_no:02d}.log"
            log_path.write_text(stdout + ("\n--- STDERR ---\n" + stderr if stderr else ""), encoding="utf-8")
            matches = re.findall(r"MEASUREMENT_JSON\s+(\{.*\})", stdout)
            if proc.returncode != 0 or not matches:
                raise SystemExit(f"Godot {version} run {run_no} failed (exit {proc.returncode}); see {log_path}")
            measurement = json.loads(matches[-1])
            if measurement.get("failures") != 0:
                raise SystemExit(f"Godot {version} run {run_no} scenario assertions failed; see {log_path}")
            report["engine_runs"].append(
                {
                    "godot_version": version,
                    "executable": str(exe.relative_to(ROOT)).replace("\\", "/"),
                    "executable_sha256": actual_hash,
                    "run": run_no,
                    "exit_code": proc.returncode,
                    "log": str(log_path.relative_to(ROOT)).replace("\\", "/"),
                    "log_sha256": sha256(log_path),
                    "measurement": measurement,
                    "environment_warning": "Failed to read the root certificate store" in stdout + stderr,
                }
            )
            print(f"Godot {version} run {run_no}: PASS; max interval {measurement.get('max_observed_interval_ms')} ms; adapter max {measurement.get('adapter_max_ms')} ms", flush=True)

    report_path.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(f"REPORT {report_path.relative_to(ROOT)}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
