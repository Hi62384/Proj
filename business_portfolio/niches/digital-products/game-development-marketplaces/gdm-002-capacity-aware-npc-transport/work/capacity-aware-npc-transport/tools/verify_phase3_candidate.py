"""Verify an exact local GDM-002 manifest in a clean temporary Godot project."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--candidate", required=True, type=Path)
    parser.add_argument("--godot", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument(
        "--appdata",
        type=Path,
        help="Optional writable Godot user-data root for sandboxed runs (sets APPDATA for child processes).",
    )
    args = parser.parse_args()

    candidate = args.candidate.resolve(strict=True)
    godot = args.godot.resolve(strict=True)
    output = args.output.resolve()
    engine_env = os.environ.copy()
    if args.appdata is not None:
        appdata = args.appdata.resolve()
        appdata.mkdir(parents=True, exist_ok=True)
        engine_env["APPDATA"] = str(appdata)
    else:
        appdata = None
    manifest_path = candidate / "MANIFEST.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    checks = []
    for entry in manifest["files"]:
        source = candidate / entry["path"]
        safe = source.resolve(strict=True).is_relative_to(candidate)
        passed = safe and source.is_file() and source.stat().st_size == entry["bytes"] and sha256(source) == entry["sha256"]
        checks.append({"path": entry["path"], "passed": passed, "sha256": sha256(source) if safe and source.is_file() else None})
    if not checks or not all(check["passed"] for check in checks):
        raise SystemExit("Candidate manifest verification failed")

    examples = [
        "examples/quickstart.gd",
        "examples/physical_transfer.gd",
        "examples/cooperative_avoidance/run.gd",
        "examples/mapped_physical_dispatch.gd",
    ]
    results = []
    with tempfile.TemporaryDirectory(prefix="gdm002-phase3-candidate-") as temp:
        project = Path(temp)
        for entry in manifest["files"]:
            src = candidate / entry["path"]
            dst = project / entry["path"]
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)
        (project / "project.godot").write_text(
            'config_version=5\n[application]\nconfig/name="GDM-002 exact candidate QA"\n'
            '[editor_plugins]\nenabled=PackedStringArray("res://addons/transit_coordinator/plugin.cfg")\n',
            encoding="utf-8",
        )
        version = subprocess.run([str(godot), "--version"], capture_output=True, text=True, timeout=20, env=engine_env)
        for script in examples:
            proc = subprocess.run(
                [str(godot), "--headless", "--path", str(project), "--script", f"res://{script}"],
                capture_output=True, text=True, timeout=90, env=engine_env,
            )
            output_text = proc.stdout + proc.stderr
            results.append({
                "kind": "example",
                "target": script,
                "returncode": proc.returncode,
                "passed": proc.returncode == 0 and "SCRIPT ERROR" not in output_text and "Parse Error" not in output_text,
                "output": output_text[-12000:],
            })
        editor = subprocess.run(
            [str(godot), "--headless", "--editor", "--path", str(project), "--quit"],
            capture_output=True, text=True, timeout=90, env=engine_env,
        )
        editor_output = editor.stdout + editor.stderr
        results.append({
            "kind": "editor_plugin_discovery",
            "target": "res://addons/transit_coordinator/plugin.cfg",
            "returncode": editor.returncode,
            "passed": editor.returncode == 0 and "SCRIPT ERROR" not in editor_output and "Parse Error" not in editor_output,
            "output": editor_output[-12000:],
        })
        report = {
            "status": "local exact-candidate QA only",
            "candidate": str(candidate),
            "manifest_sha256": sha256(manifest_path),
            "manifest_files_verified": len(checks),
            "manifest_checks": checks,
            "godot_executable_sha256": sha256(godot),
            "godot_version": (version.stdout + version.stderr).strip(),
            "isolated_appdata": str(appdata) if appdata is not None else None,
            "results": results,
            "all_passed": all(item["passed"] for item in results),
            "limits": "One local Windows engine run; no ownership, license, platform acceptance or release permission implied.",
        }
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"status": report["status"], "godot_version": report["godot_version"], "manifest_files_verified": report["manifest_files_verified"], "results": [{"kind": x["kind"], "target": x["target"], "passed": x["passed"], "returncode": x["returncode"]} for x in results], "all_passed": report["all_passed"], "output": str(output)}, indent=2))
    return 0 if report["all_passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
