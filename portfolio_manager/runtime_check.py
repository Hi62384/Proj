"""Opt-in acceptance against the owner's actual configured Codex runtime.

No real portfolio, account browser or third-party delivery data is supplied.
The default is catalog-only; inference and executable sandbox checks are explicit.
"""
import argparse
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event, Timer
from types import SimpleNamespace
from uuid import uuid4

from portfolio_autopilot.codex_relay.codex import Codex
from portfolio_autopilot.codex_relay.diagnostics import sanitize
from .development import BubblewrapVerifier
from .resources import host_memory
from .runner import OfficialExecutor


def _choice(catalog, model='', effort=''):
    if not catalog:
        raise ValueError('The authenticated runtime returned no selectable models.')
    if model and model not in catalog:
        raise ValueError('The requested model is not in the authenticated catalog.')
    if not model:
        eligible = [name for name, levels in catalog.items()
                    if not effort or levels is not None and effort in levels]
        if not eligible:
            raise ValueError('No available model advertises that reasoning effort.')
        model = eligible[0]
    levels = catalog[model]
    if effort and (levels is None or effort not in levels):
        raise ValueError('The selected model does not advertise that reasoning effort.')
    if not effort and levels:
        effort = next((value for value in ('minimal', 'low', 'medium', 'high', 'xhigh')
                       if value in levels), '')
    return model, effort


def check(repo, *, inference=False, sandbox=False, model='', effort='', timeout=180):
    if not 30 <= timeout <= 600:
        raise ValueError('Choose a diagnostic timeout between 30 and 600 seconds.')
    repo = Path(repo).resolve(strict=True)
    stopped = Event()
    timer = Timer(timeout, stopped.set)
    timer.daemon = True
    report = dict(catalog='not run', inference='not requested', resume='not requested',
                  sandbox='not requested')
    total, available = host_memory()
    report.update(host_total_mib=total, host_available_mib_before=available)
    timer.start()
    try:
        with TemporaryDirectory(prefix='portfolio-runtime-check-') as temporary:
            base = Path(temporary).resolve()
            if base.is_relative_to(repo):
                raise ValueError('Diagnostic storage must be outside the checkout.')
            workspace = base / uuid4().hex
            workspace.mkdir()
            (workspace / 'AGENTS.md').write_text('Synthetic diagnostic only. No external actions.\n',
                                                 encoding='utf-8')
            staged = SimpleNamespace(repo=repo, root=workspace, run_dir=workspace)
            runner = OfficialExecutor(runtime_base=base, codex_factory=lambda cfg: Codex(
                cfg, research=False, no_workspace_tools=True))
            with runner.session(staged, stopped) as config:
                report['backend'] = config.execution_backend
                catalog = Codex(config, research=True).list_models(stopped)
                selected_model, selected_effort = _choice(catalog, model, effort)
                report.update(catalog='passed', model_count=len(catalog),
                              selected_model=selected_model, selected_effort=selected_effort)
                if inference:
                    report['inference'] = 'running'
                    config.model = selected_model
                    config.reasoning_effort = selected_effort
                    config.discover_models = False
                    marker = 'PORTFOLIO-CHECK-' + uuid4().hex[:12]
                    saved = []
                    def turn(prompt, thread=None):
                        return runner._turn(config, prompt, SimpleNamespace(paths=()), stopped,
                                            lambda *_: None, saved.append, thread_id=thread)
                    result = turn('Synthetic connectivity check. No tools or actions. Return kind=result '
                                  'and summary exactly this text: ' + marker)
                    if stopped.is_set() or result.get('kind') != 'result' or result.get('summary', '').strip() != marker or len(saved) != 1:
                        raise ValueError('The live synthetic inference did not return the required marker.')
                    report['inference'] = 'passed'
                    report['resume'] = 'running'
                    thread = saved[0]
                    result = turn('Return the exact marker from the immediately previous synthetic check '
                                  'as summary with kind=result. No tools or actions.', thread)
                    if (stopped.is_set() or result.get('kind') != 'result' or
                            result.get('summary', '').strip() != marker or saved != [thread, thread]):
                        raise ValueError('The actual resumed thread did not preserve the previous marker.')
                    report['resume'] = 'passed'
                if sandbox:
                    report['sandbox'] = 'running'
                    folder = base / 'sandbox-fixture'
                    (folder / 'checks').mkdir(parents=True)
                    (folder / 'checks/test_runtime.py').write_text(
                        'import unittest\nclass Check(unittest.TestCase):\n'
                        '    def test_arithmetic(self): self.assertEqual(sum(range(5)), 10)\n',
                        encoding='utf-8')
                    (folder / 'checks/runtime.test.sh').write_text(
                        "set -eu\nprintf '1..1\\n'\ntest \"$((2+2))\" = 4\nprintf 'ok 1 - arithmetic\\n'\n",
                        encoding='utf-8')
                    scope = SimpleNamespace(folder='checks', test_paths=('checks/test_runtime.py', 'checks/runtime.test.sh'))
                    verifier = BubblewrapVerifier(config.wsl_distribution if config.execution_backend == 'wsl' else None)
                    if verifier.run(SimpleNamespace(root=folder, scope=scope), stopped) != 2:
                        raise ValueError('The isolated runtime did not execute the expected check.')
                    report['sandbox'] = 'passed'
            if stopped.is_set():
                raise InterruptedError('The diagnostic reached its time limit.')
        report['successful'] = True
    except (Exception, KeyboardInterrupt) as error:
        stopped.set()
        for key in ('catalog', 'inference', 'resume', 'sandbox'):
            if report[key] == 'running' or key == 'catalog' and report[key] == 'not run':
                report[key] = 'failed'
        report.update(successful=False, error=sanitize(error)[:500])
    finally:
        timer.cancel()
        report['host_available_mib_after'] = host_memory()[1]
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--repo', type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument('--inference', action='store_true', help='Opt in to two small authenticated AI turns')
    parser.add_argument('--sandbox', action='store_true', help='Execute one real isolated local test')
    parser.add_argument('--model', default='')
    parser.add_argument('--effort', default='')
    parser.add_argument('--timeout', type=int, default=180)
    args = parser.parse_args(argv)
    report = check(args.repo, inference=args.inference, sandbox=args.sandbox,
                   model=args.model, effort=args.effort, timeout=args.timeout)
    print(json.dumps(report, indent=2))
    return 0 if report['successful'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
