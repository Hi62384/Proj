"""Run selected combined fleet checks on locally supplied Godot consoles."""
import hashlib, json, os, subprocess, sys, tempfile
from pathlib import Path
r = Path(__file__).resolve().parent
cases = {"test_swept_junction.gd":"Swept junction reservation: PASS", "test_restore_priority_occupancy.gd":"Restored junction occupancy: PASS", "test_fleet_dispatch_restore.gd":"Temporary game fleet dispatch reconstruction: PASS", "test_junction_crossing_restore.gd":"Temporary game junction crossing reconstruction: PASS", "test_capacity_two_crossing_restore.gd":"Temporary game capacity-two crossing reconstruction: PASS", "test_multi_junction_dispatch.gd":"Temporary game multi-junction dispatch: PASS", "test_footprint_clearance.gd":"Temporary game footprint clearance: PASS"}
hashfile = lambda p: hashlib.sha256(p.read_bytes()).hexdigest()
report = {"status":"local_test_only", "scope":"Temporary game experimental dispatcher; bounded scenarios, not general collision or swept-footprint guarantee", "dispatcher_sha256":hashfile(r/"physical_vehicle_dispatcher.gd"), "runs":[]}
for arg in sys.argv[1:]:
    engine=Path(arg).resolve(strict=True)
    run={"engine":engine.name,"console_sha256":hashfile(engine),"cases":[]}
    report["runs"].append(run)
    with tempfile.TemporaryDirectory(prefix="fleet-compat-") as scratch:
        env=os.environ.copy(); env["APPDATA"]=scratch; env["LOCALAPPDATA"]=scratch
        for script,marker in cases.items():
            try:
                proc=subprocess.run([str(engine),"--headless","--path",str(r),"--script","res://"+script],env=env,text=True,capture_output=True,timeout=120)
                out=proc.stdout+proc.stderr
                errors=[line for line in out.splitlines() if "ERROR:" in line and "Failed to read the root certificate store" not in line]
                passed=proc.returncode==0 and marker in out and "SCRIPT ERROR" not in out and not errors
                detail="" if passed else out[-4000:]
            except subprocess.TimeoutExpired:
                passed=False; detail="Timeout after 120 seconds"
            run["cases"].append({"script":script,"fixture_sha256":hashfile(r/script),"passed":passed,"failure_details":detail})
            print(engine.name,script,"PASS" if passed else "FAIL",flush=True)
            (r.parent/"FLEET_COMBINED_REGRESSION_2026-11-30.json").write_text(json.dumps(report,indent=2)+"\n",encoding="utf-8")
sys.exit(0 if report["runs"] and all(c["passed"] for run in report["runs"] for c in run["cases"]) else 1)
