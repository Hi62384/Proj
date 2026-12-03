# Portfolio Manager audit — December 3, 2026

This audit compares the checkout with the owner's portfolio workflow and the
[Franchise architecture requirements](PORTFOLIO_MANAGER_FRANCHISE_REQUIREMENTS.md).
It began from `main` at `f33fb8a4a60639e821fc3b33036da29db4f1bdb6`; changes are
developed on `dev/portfolio-audit-2026-12-03`. Historical verification in the
[overhaul checkpoint](PORTFOLIO_MANAGER_OVERHAUL.md) remains historical evidence,
not proof of a working live integration in this environment.

The application has a substantial working local portfolio system. Its current
integrations support specific bounded tasks. The broader goal of managing any
website or installed application, continuously operating income businesses and
automatically performing every assignment is not implemented end to end.

## Capability matrix

| Area | Implemented behavior | Current boundary |
| --- | --- | --- |
| Organization | Franchises, finite projects and finished records; stable logical parent IDs; mixed project/franchise descendants; nearest-ancestor franchise ownership. | Logical nesting does not require deeper physical paths. Moves and deletion remain constrained by scope, descendants and retained history. |
| Creation and navigation | Niche and record creation controls, optional instructions, scoped Working Projects, platform/type filters, deadlines, progress and effort estimates. | Progress is recorded or estimated; displaying a percentage does not independently establish completion. A generated deadline is a planning date, not an employer's commitment. |
| Completion and retention | Standalone finished receipts, reopened work, franchise-owned completion absorption, retained evidence and continuing-franchise relocation. | Completion gates require the appropriate evidence. An existing artifact, archived receipt or saved plan does not establish a live publication, payment or sale. |
| Research and decision making | Existing-idea or open-ended discovery; Phase 1a followed by an independent Phase 1b turn; source-open checks; full-record validation; snapshot checks; resumable materialization of verified local plans. | The full research structure is still used for small tasks. There is no complete lightweight/standard/deep workflow with enforced per-project inference-credit ceilings. An independent AI review and valid source structure do not prove market demand. |
| Franchise management | Reviewed profile and activity summaries inform two-pass management research; resulting local projects belong to the selected franchise. | Management depends on the records and summaries available locally. It does not automatically have every platform metric, message or private work product. Owner review controls what private context goes to hosted AI. |
| Embedded conversations | Separate persistent conversations attached to a franchise or project, with saved transcripts and App Server thread recovery. | These conversations provide research and planning. Execution is performed through the dedicated worker/draft/browser/graphical controls, rather than arbitrary actions from every chat turn. Live replies depend on a working selected runtime and login. |
| Paid work and communications | Read-only IMAP fetch, private messages and threads, reviewed excerpts, assignment tracking and private deliverable projects. | Message-to-assignment triage requires an owner selection/review. This is not a general autonomous inbox agent, job-board integration or OAuth-only email connector. Applications and outbound messages retain their own explicit controls. |
| Scoped implementation | Independent worker claims, checkpoints, private drafts and scoped development; reviewed file application and isolated Python/Node verification where configured. | The worker operates within the supported scope and tools. Tests authored with a draft are useful checks, not independent assurance. Local sandbox availability is required for real isolated test execution. |
| Independent browsers | Separate franchise Chromium profiles and background inspection; bounded downloads, form preparation and specifically reviewed submission/upload paths. | Agent access is explicitly shared and current-origin scoped. Following inspected GET links and approved form actions is not universal support for JavaScript applications, uploads, logins or every website workflow. The owner's ordinary browser window need not be the worker window. |
| Independent graphical work | Isolated Linux/WSL virtual displays for the configured text and Blender operations; project-scoped sharing, previews, input and bounded exports. | This is not arbitrary control of all installed Windows applications. Interactive Blender rendering and AI visual operation have environment-specific limits; an isolated display existing does not verify a full AI-driven graphical task. |
| Ongoing audience/content operations | Content/publication history, entered measurements, franchise strategy and review schedules. | Native analytics ingestion, autonomous cross-platform publishing, collaborations and sponsorship operations are not a complete integrated channel manager. Saved counters and scheduled reviews require actual data and authorized actions. |
| Financial tracking and investing | Scoped ledger entries, financial summaries and planning/research across income models. | There is no automatic investment execution, guaranteed earnings or universal payment/analytics import. Research and bookkeeping are separate from transactions. |
| Background concurrency | Independent scoped jobs, claim/recovery logic, configurable worker/AI/browser limits and graphical resource bounds; stop and emergency-stop controls. | Limits do not imply unlimited machine capacity, automatic game detection or a hard aggregate GPU/inference-cost budget. Broad foreground desktop controls remain an optional Computer Bridge path. |

The implementation paths behind these distinctions include
[`franchise_hierarchy.py`](../business_portfolio/tools/franchise_hierarchy.py),
[`research.py`](../portfolio_manager/research.py),
[`discovery.py`](../portfolio_manager/discovery.py),
[`management_evidence.py`](../portfolio_manager/management_evidence.py),
[`conversations.py`](../portfolio_manager/conversations.py),
[`communications.py`](../portfolio_manager/communications.py),
[`worker_browser.py`](../portfolio_manager/worker_browser.py),
[`graphical.py`](../portfolio_manager/graphical.py), and
[`account_scheduler.py`](../portfolio_manager/account_scheduler.py).

## UI changes and review

The workspace now organizes details into six tabs and keeps the selected
record's main creation, research, management and inbox actions visible in their
context. Franchise terminology is used for the ongoing record; finite historical
work is labeled Finished Project. Private project controls continue to use the
private work path rather than exposing those records as public files.

The tree separates title, progress and due date into columns and refreshes
project metadata. The Working Projects list no longer draws its underlying item
text over the custom row labels, and its rows resize to the actual viewport.
The finished view respects the selected niche/ancestry and displays the retained
project snapshot. Franchise research can review and share its profile explicitly,
including for Research My Idea, while leaving unselected private context local.

The dedicated UI verification run executed 81 isolated workspace/conversation cases:
79 passed and two Windows-only cases were skipped. Screenshots were inspected
at the normal 1280 × 800 workspace size; this is a check of the rendered fixture
layout, not verification of an authenticated external service. The final combined
suite below supersedes this intermediate test count when more regressions are
added. The relevant implementation and regressions are
[`workspace_window.py`](../portfolio_manager/workspace_window.py) and
[`test_workspace_window.py`](../portfolio_manager/tests/test_workspace_window.py).

Final visual checks rendered all six franchise tabs, the niche view, a public
project and a private project at both 1280 × 800 and 900 × 650. The resulting
18 states have no horizontal overflow or undersized visible action buttons;
long forms retain vertical scrolling. Messages and private drafting controls
were adjusted after these checks, with a dedicated
[`test_ui_layout.py`](../portfolio_manager/tests/test_ui_layout.py) regression.
The screenshot below uses synthetic demonstration records, not a live channel.

![Franchise workspace with contextual actions, nested records, deadlines and progress](images/portfolio-manager-workspace.png)

## Verification coverage

The previous GitHub workflow selected eight legacy Portfolio Manager modules,
workspace-window cases and one worker case. New franchise, research, private
project, financial, conversation and execution modules could change without
being exercised by that workflow.

The new [offline runner](../portfolio_manager/tests/run_offline.py) discovers
every `test_*.py` module. It runs each Qt test method in a fresh Python process to
avoid cross-test native-object lifetime failures, and groups other tests by
module. Normal unittest class fixtures and skipped tests are retained. Import
errors, empty discovery, assertion failures, timeouts and native process crashes
all fail the run. The JSON report records totals, skip reasons and failing output.
The runner's own tests cover these failure modes and explicit integration opt-ins.

Two Windows fixture modules previously failed import on Linux because they
loaded `msvcrt` before their tests could be skipped. Their platform guards now
leave the tests discoverable and explicitly skipped on unsupported hosts.

The CI workflow uses read-only repository permissions, installs the shared
application requirements, checks the deterministic browser/index against
committed output, runs both offline suites and uploads the Portfolio Manager
JSON report. Discovery failures also write an unsuccessful report with their
error, so a missing dependency remains visible in the artifact. It no longer
writes directly to `main`.

The first expanded GitHub run exposed a CI-only missing Pillow dependency;
installing only Qt had been sufficient for the old selected tests. CI now uses
`apps/codex_desktop_assistant/requirements.txt` rather than maintaining a second
incomplete dependency list. A separate pre-existing factory-drafts workflow
failed before creating any jobs because it referenced `runner.temp` in job-level
environment variables. Its workspace setting now lives in the build step's
environment, as permitted by GitHub's
[context-availability rules](https://docs.github.com/en/actions/reference/workflows-and-actions/contexts#context-availability).
The manual trigger and factory validation/generation steps are preserved. All
40 factory tests passed locally, and the exact build-step script produced 69
synthetic artifact files with the default dispatch inputs in a disposable
workspace. This verification did not dispatch or publish the workflow remotely.

The final combined offline verification completed successfully in a clean Linux
virtual environment, with system and user site packages disabled, after
installing the shared requirements. `pip check` reported no broken requirements.
The environment used Python 3.12.16, PySide6 6.12.1, Pillow 12.3.0 and Node 24.22.3:

| Check | Observed result |
| --- | --- |
| All Portfolio Manager regressions | 445 tests executed: 382 passed, 63 skipped, zero failures/errors; 159 isolated processes; 58.745 seconds. |
| UI and lifecycle targeted verification | After the narrow-window fixes and deadline provenance adjustment: 94 tests executed, 92 passed, two Windows-only skips, zero failures/errors; includes the new layout regression. These cases are included in the subsequent full suite above and are not additional unique tests. |
| Business portfolio regressions | 108 tests executed: 107 passed, one Windows CMD case skipped; zero failures/errors. |
| Python compilation | `compileall` passed for Portfolio Manager and business portfolio tools/tests. |
| Generated views | `build_browser.py --check` passed: one active project, 24 niche nodes and 140 source records. |
| Commercial validation | `commercial_checks.py --portfolio business_portfolio` passed for the active record and explicit scenarios. |
| Verification infrastructure | Runner self-tests are included above; workflow YAML, read-only permissions, no CI commit/push commands, documentation links and whitespace checks passed. |

Of the 63 Portfolio Manager skips, 44 require Windows-specific APIs or IPC, nine
are opt-in local Chromium fixtures, five are opt-in graphical/Blender fixtures,
and five require a provisioned sandbox/WSL runtime. None is counted as a pass.
No hosted inference, real account publication, outbound communication or
financial transaction was performed by these offline checks. The initial broad
sweep identified failures; the results in this table are from the subsequent
combined run, after the fixes and regression updates.

The first published core-fix checkpoint is
`30896ce851bf6feb6a223557e5a4239a5fb4e632` on the development branch. The repository
tree was verified to match the local core-fix checkpoint `f3a3a2b`; the local hash
and published hash differ because the delivery path created the remote commit.

### Reproduce the offline checks

```sh
python -m compileall -q portfolio_manager business_portfolio/tools business_portfolio/tests
python business_portfolio/tools/build_browser.py
python business_portfolio/tools/build_browser.py --check
git diff --exit-code -- business_portfolio/PROJECT_INDEX.json business_portfolio/PROJECT_BROWSER.html
python business_portfolio/tools/commercial_checks.py --portfolio business_portfolio
python -m unittest discover -s business_portfolio/tests -v
python -m portfolio_manager.tests.run_offline --report /tmp/portfolio-manager-regressions.json
```

Install `apps/codex_desktop_assistant/requirements.txt` before running the suite;
the complete shared runtime includes both headless Qt and document/image helpers
imported by integration tests. Node 22 or later exercises the real Node test
protocol fixture. A missing Node runtime is reported as a skip, so it should be
installed for complete offline verification. CI installs Node explicitly.

For a focused rerun, use `--module test_research_jobs` or another discovered
module. `--list` shows the batches without running test methods. Future test
modules that use Qt indirectly should declare `QT_PROCESS_ISOLATION = True`.

Local integration fixtures require `--allow-local-integrations` **and** their
existing environment opt-in: `PM_TEST_CHROMIUM=1`, `PM_TEST_GRAPHICS=1`,
`PM_TEST_BLENDER=1`, `PM_TEST_BLENDER_GUI=1`, or `PORTFOLIO_TEST_SANDBOX` for an
explicitly provisioned test sandbox. They are disabled by default, even if a
parent shell happens to contain one of those variables. `live_*.py` scripts are
never collected. Hosted Codex, real account workflows, Windows-specific IPC and
graphical environment behavior need their own explicitly selected verification;
offline results do not establish them.

## Remaining product work

The most useful next implementation slices are proportionate research with
visible credit/time budgets, supported job/inbox integrations that turn reviewed
opportunities into assignments, and one complete content-platform workflow with
real metrics, publishing and post-publication review. Each should have observable
success criteria and testable recovery before expanding platform coverage.

General computer/web autonomy should be described in terms of the specific
supported tools and environments. Neither a successful mocked AI turn nor a
clean UI screenshot establishes that every external application can be operated
without supervision. The audit distinguishes these product gaps from the
confirmed bugs fixed in the development branch.
