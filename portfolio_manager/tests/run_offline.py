"""Run every Portfolio Manager regression without sharing Qt object lifetimes.

Usage: python -m portfolio_manager.tests.run_offline --report /tmp/portfolio-tests.json

Qt modules are discovered from their imports; a module with an indirect Qt
fixture can opt into the same isolation with QT_PROCESS_ISOLATION = True.
Browser, graphical and provisioned-sandbox fixtures require both their existing
environment opt-in and --allow-local-integrations. live_*.py scripts, including
hosted Codex checks, are never discovered by this runner.
"""
from __future__ import annotations

import argparse
import ast
from dataclasses import dataclass
import importlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest


TEST_ROOT = Path(__file__).resolve().parent
REPO_ROOT = TEST_ROOT.parents[1]
OPT_IN_VARIABLES = (
    "PM_TEST_CHROMIUM", "PM_TEST_GRAPHICS", "PM_TEST_BLENDER",
    "PM_TEST_BLENDER_GUI", "PORTFOLIO_TEST_SANDBOX",
)
COUNT_FIELDS = ("tests_run", "passed", "failures", "errors", "skipped",
                "expected_failures", "unexpected_successes")


@dataclass(frozen=True)
class Batch:
    name: str
    expected: int
    isolated_qt: bool


def test_ids(suite):
    for item in suite:
        if isinstance(item, unittest.TestSuite):
            yield from test_ids(item)
        else:
            yield item.id()


def uses_qt(path: Path) -> bool:
    """Include imports inside test methods, not only module-level imports."""
    tree = ast.parse(path.read_text(encoding="utf-8-sig"), filename=str(path))
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            names = [node.module or ""]
        else:
            continue
        if any(name.split(".")[0] in {"PySide6", "PyQt6", "PySide2", "PyQt5"}
               for name in names):
            return True
    return False


def discover(modules=(), *, root=TEST_ROOT, repo=REPO_ROOT) -> list[Batch]:
    paths = sorted(root.rglob("test_*.py"))
    available = {".".join(path.relative_to(repo).with_suffix("").parts): path
                 for path in paths}
    selected = {name if "." in name else f"portfolio_manager.tests.{name}"
                for name in modules}
    unknown = selected - available.keys()
    if unknown:
        raise ValueError("Unknown test module(s): " + ", ".join(sorted(unknown)))
    batches = []
    for name, path in available.items():
        if selected and name not in selected:
            continue
        module = importlib.import_module(name)
        loader = unittest.TestLoader()
        suite = loader.loadTestsFromModule(module)
        if loader.errors:
            raise RuntimeError("\n".join(loader.errors))
        ids = list(test_ids(suite))
        if not ids:
            raise ValueError(f"No tests discovered in {name}")
        isolated = uses_qt(path) or getattr(module, "QT_PROCESS_ISOLATION", False)
        if isolated:
            batches.extend(Batch(identifier, 1, True) for identifier in ids)
        else:
            batches.append(Batch(name, len(ids), False))
    if not batches:
        raise ValueError("No test modules discovered; refusing an empty success")
    return batches


def test_environment(environment, allow_local_integrations=False):
    result = dict(environment)
    result["QT_QPA_PLATFORM"] = "offscreen"
    result["PYTHONUNBUFFERED"] = "1"
    result["PYTHONIOENCODING"] = "utf-8"
    result["PYTHONUTF8"] = "1"
    if os.name == "nt":
        # tempfile may otherwise return an 8.3 alias for the user profile.
        # Canonicalize only the existing test root, never the tested paths.
        temp_root = str(Path(tempfile.gettempdir()).resolve(strict=True))
        result["TMP"] = result["TEMP"] = temp_root
    if not allow_local_integrations:
        for name in OPT_IN_VARIABLES:
            result.pop(name, None)
    return result


class ReportingResult(unittest.TextTestResult):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.passed = 0

    def addSuccess(self, test):
        super().addSuccess(test)
        self.passed += 1


def run_child(name: str, report: Path) -> int:
    suite = unittest.defaultTestLoader.loadTestsFromName(name)
    discovered = suite.countTestCases()
    result = unittest.TextTestRunner(verbosity=2, resultclass=ReportingResult).run(suite)
    summary = dict(tests_run=result.testsRun, passed=result.passed,
                   failures=len(result.failures), errors=len(result.errors),
                   skipped=len(result.skipped), expected_failures=len(result.expectedFailures),
                   unexpected_successes=len(result.unexpectedSuccesses))
    summary["skip_reasons"] = [{"test": test.id(), "reason": reason}
                               for test, reason in result.skipped]
    summary["failed_tests"] = [test.id() for test, _ in result.failures + result.errors]
    summary["failed_tests"].extend(test.id() for test in result.unexpectedSuccesses)
    summary["discovered"] = discovered
    summary["successful"] = result.wasSuccessful() and discovered > 0
    report.write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    return 0 if summary["successful"] else 1


def run_batch(batch: Batch, report: Path, environment, timeout: float):
    command = [sys.executable, "-m", "portfolio_manager.tests.run_offline",
               "--child", batch.name, "--child-report", str(report)]
    started = time.monotonic()
    failure = None
    output = ""
    returncode = None
    try:
        process = subprocess.run(command, cwd=REPO_ROOT, env=environment,
                                 capture_output=True, text=True, encoding="utf-8",
                                 errors="replace", timeout=timeout)
        output = process.stdout + process.stderr
        returncode = process.returncode
    except subprocess.TimeoutExpired as exc:
        failure = f"Timed out after {timeout:g} seconds"
        for value in (exc.stdout, exc.stderr):
            output += value.decode("utf-8", errors="replace") if isinstance(value, bytes) else (value or "")
    except OSError as exc:
        failure = f"Could not start test process: {exc}"
    try:
        summary = json.loads(report.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        summary = {field: 0 for field in COUNT_FIELDS}
        failure = failure or "Test process did not produce a result (possible import error or native crash)"
    if returncode not in (None, 0):
        failure = failure or f"Test process exited with {returncode}"
    if not failure and summary.get("discovered") != batch.expected:
        failure = f"Expected {batch.expected} tests but child discovered {summary.get('discovered', 0)}"
    if not failure and not summary.get("successful"):
        failure = "Test result was unsuccessful"
    summary.update(name=batch.name, expected=batch.expected, isolated_qt=batch.isolated_qt,
                   seconds=round(time.monotonic() - started, 3), returncode=returncode,
                   successful=not bool(failure))
    if failure:
        summary["failure"] = failure
        summary["output"] = output
    label = "FAIL" if failure else "PASS"
    print(f"{label} {batch.name}: {summary['tests_run']} tests, {summary['skipped']} skipped "
          f"({summary['seconds']:.2f}s)", flush=True)
    if failure:
        print(failure + "\n" + output, flush=True)
    return summary


def write_report(path: Path | None, report) -> None:
    if path:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")


def main(argv=None) -> int:
    # Preserve diagnostics rather than crashing on a Windows code page.
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, 'reconfigure'):
            stream.reconfigure(errors='backslashreplace')
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--module", action="append", default=[], help="Run only this test module (repeatable)")
    parser.add_argument("--report", type=Path, help="Write complete JSON results, including skip reasons")
    parser.add_argument("--timeout", type=float, default=180, help="Seconds allowed per isolated process")
    parser.add_argument("--allow-local-integrations", action="store_true",
                        help="Honor explicit browser, graphical and sandbox fixture environment opt-ins")
    parser.add_argument("--list", action="store_true", help="List execution batches without running tests")
    parser.add_argument("--child", help=argparse.SUPPRESS)
    parser.add_argument("--child-report", type=Path, help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    if args.child:
        if args.child_report is None:
            parser.error("--child-report is required with --child")
        return run_child(args.child, args.child_report)
    if args.timeout <= 0:
        parser.error("--timeout must be positive")
    environment = test_environment(os.environ, args.allow_local_integrations)
    # Skip decorators are evaluated during discovery, so use the same opt-ins
    # here and in children. This process is the runner, not an imported fixture.
    for name in OPT_IN_VARIABLES:
        if name not in environment:
            os.environ.pop(name, None)
    os.environ.update(environment)
    try:
        batches = discover(args.module)
    except Exception as exc:
        write_report(args.report, dict(expected=0, counts={field: 0 for field in COUNT_FIELDS},
                     failed_batches=[], successful=False, seconds=0, batches=[],
                     discovery_error=f"{type(exc).__name__}: {exc}"))
        print(f"Discovery failed: {exc}", file=sys.stderr)
        return 1
    expected = sum(batch.expected for batch in batches)
    print(f"Discovered {expected} tests in {len(batches)} processes "
          f"({sum(batch.isolated_qt for batch in batches)} isolated Qt tests).", flush=True)
    if args.list:
        for batch in batches:
            print(f"{batch.expected:3} {'Qt' if batch.isolated_qt else 'module':6} {batch.name}")
        return 0
    started = time.monotonic()
    with tempfile.TemporaryDirectory(prefix="portfolio-regression-") as temporary:
        results = [run_batch(batch, Path(temporary) / f"{index}.json", environment, args.timeout)
                   for index, batch in enumerate(batches)]
    counts = {field: sum(result[field] for result in results) for field in COUNT_FIELDS}
    failed_batches = [result["name"] for result in results if not result["successful"]]
    report = dict(expected=expected, counts=counts, failed_batches=failed_batches,
                  successful=not failed_batches,
                  seconds=round(time.monotonic() - started, 3), batches=results)
    write_report(args.report, report)
    print("\nTOTAL " + ", ".join(f"{key}={value}" for key, value in counts.items())
          + f", failed_processes={len(failed_batches)}, elapsed={report['seconds']:.2f}s", flush=True)
    return 0 if report["successful"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
