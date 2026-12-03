"""Prevent skipped modules or crashed test children from producing a green CI."""
from contextlib import redirect_stderr, redirect_stdout
import io
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import uuid

from portfolio_manager.tests import run_offline


class OfflineSuiteTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.name = "suite_fixture_" + uuid.uuid4().hex
        self.package = self.root / self.name
        self.package.mkdir()
        (self.package / "__init__.py").write_text("", encoding="utf-8")
        sys.path.insert(0, str(self.root))
        self.addCleanup(sys.path.remove, str(self.root))
        self.addCleanup(self._remove_imports)

    def _remove_imports(self):
        for name in tuple(sys.modules):
            if name == self.name or name.startswith(self.name + "."):
                del sys.modules[name]

    def module(self, name, code):
        (self.package / (name + ".py")).write_text(code, encoding="utf-8")
        return self.name + "." + name

    def discover(self):
        return run_offline.discover(root=self.package, repo=self.root)

    def test_new_modules_are_discovered_and_qt_methods_are_isolated(self):
        case = ("import unittest\nclass Cases(unittest.TestCase):\n"
                " def test_first(self): pass\n def test_second(self): pass\n")
        ordinary = self.module("test_ordinary", case)
        qt = self.module("test_qt", "QT_PROCESS_ISOLATION = True\n" + case)
        self.module("live_hosted_turn", "raise AssertionError('must never import live checks')\n")
        batches = self.discover()
        self.assertEqual([(batch.name, batch.expected, batch.isolated_qt) for batch in batches],
                         [(ordinary, 2, False), (qt + ".Cases.test_first", 1, True),
                          (qt + ".Cases.test_second", 1, True)])
        source = self.root / "nested_import.py"
        source.write_text("def test_dialog():\n from PySide6.QtWidgets import QApplication\n", encoding="utf-8")
        self.assertTrue(run_offline.uses_qt(source))

    def test_empty_discovery_and_empty_modules_are_errors(self):
        with self.assertRaisesRegex(ValueError, "No test modules"):
            self.discover()
        self.module("test_empty", "value = 1\n")
        with self.assertRaisesRegex(ValueError, "No tests discovered"):
            self.discover()

    def test_import_errors_are_not_silently_skipped(self):
        self.module("test_broken", "raise ImportError('missing fixture dependency')\n")
        with self.assertRaisesRegex(ImportError, "missing fixture dependency"):
            self.discover()

    def test_discovery_failure_still_writes_an_unsuccessful_report(self):
        for error in (ImportError("missing fixture dependency"), ValueError("No test modules discovered")):
            with self.subTest(error=type(error).__name__):
                report = self.root / "reports" / "discovery.json"
                with patch.object(run_offline, "discover", side_effect=error), \
                     patch.dict(run_offline.os.environ), redirect_stderr(io.StringIO()):
                    self.assertEqual(run_offline.main(["--report", str(report)]), 1)
                summary = json.loads(report.read_text(encoding="utf-8"))
                self.assertFalse(summary["successful"])
                self.assertEqual(summary["counts"]["tests_run"], 0)
                self.assertEqual(summary["discovery_error"], f"{type(error).__name__}: {error}")

    def test_local_integrations_require_explicit_runner_opt_in(self):
        environment = {name: "1" for name in run_offline.OPT_IN_VARIABLES}
        environment["QT_QPA_PLATFORM"] = "xcb"
        offline = run_offline.test_environment(environment)
        self.assertFalse(set(run_offline.OPT_IN_VARIABLES) & offline.keys())
        self.assertEqual(offline["QT_QPA_PLATFORM"], "offscreen")
        opted_in = run_offline.test_environment(environment, True)
        self.assertTrue(all(opted_in[name] == "1" for name in run_offline.OPT_IN_VARIABLES))
        self.assertEqual(environment["QT_QPA_PLATFORM"], "xcb")

    def test_child_reports_pass_failure_skip_and_expected_failure(self):
        name = self.module("test_results", """import unittest
class Cases(unittest.TestCase):
 def test_pass(self): pass
 def test_fail(self): self.fail('fixture failure')
 @unittest.skip('fixture unavailable')
 def test_skip(self): pass
 @unittest.expectedFailure
 def test_expected(self): self.fail('known fixture failure')
""")
        report = self.root / "results.json"
        with redirect_stderr(io.StringIO()):
            result = run_offline.run_child(name, report)
        summary = json.loads(report.read_text(encoding="utf-8"))
        self.assertEqual(result, 1)
        self.assertEqual([summary[key] for key in ("tests_run", "passed", "failures", "skipped", "expected_failures")],
                         [4, 1, 1, 1, 1])
        self.assertEqual(summary["skip_reasons"][0]["reason"], "fixture unavailable")

    def test_class_fixture_skip_is_a_reported_skip_not_an_empty_suite(self):
        name = self.module("test_class_skip", """import unittest
class Cases(unittest.TestCase):
 @classmethod
 def setUpClass(cls): raise unittest.SkipTest('fixture unavailable')
 def test_unused(self): pass
""")
        report = self.root / "class-skip.json"
        with redirect_stderr(io.StringIO()):
            self.assertEqual(run_offline.run_child(name, report), 0)
        summary = json.loads(report.read_text(encoding="utf-8"))
        self.assertEqual((summary["discovered"], summary["tests_run"], summary["skipped"]), (1, 0, 1))

    def test_crash_after_successful_report_is_still_a_failure(self):
        report = self.root / "crash.json"
        summary = {field: 0 for field in run_offline.COUNT_FIELDS}
        summary.update(discovered=1, tests_run=1, passed=1, successful=True)
        report.write_text(json.dumps(summary), encoding="utf-8")
        crashed = subprocess.CompletedProcess([], -11, "", "native teardown failed")
        with patch.object(run_offline.subprocess, "run", return_value=crashed), redirect_stdout(io.StringIO()):
            result = run_offline.run_batch(run_offline.Batch("fixture", 1, True), report, {}, 5)
        self.assertFalse(result["successful"])
        self.assertIn("-11", result["failure"])
        self.assertIn("native teardown failed", result["output"])

    def test_timeout_without_report_is_a_failure(self):
        timeout = subprocess.TimeoutExpired([], 5, output=b"unfinished test")
        with patch.object(run_offline.subprocess, "run", side_effect=timeout), redirect_stdout(io.StringIO()):
            result = run_offline.run_batch(run_offline.Batch("fixture", 1, False),
                                           self.root / "missing.json", {}, 5)
        self.assertFalse(result["successful"])
        self.assertEqual(result["tests_run"], 0)
        self.assertIn("Timed out", result["failure"])
        self.assertIn("unfinished test", result["output"])
