# Integrated Portfolio Manager workflow

## Create New and Work

Select a niche, project or franchise in the file tree. Create New has three modes: Project, Franchise, and None (conversation only). The model, reasoning effort, cost ceiling and day limit are saved preferences. A creation request is researched and independently verified against the selected context. Choose 1–12 independent research attempts per batch. Rejected opportunities are automatically reconsidered within the saved limit; Continue research starts another batch of the same run, retaining all previous research and evidence. A failed opportunity can be revised; no record is created until its reviewed proposal is accepted. Inspect the full research and plan before approving. Routine tasks and larger opportunities are treated separately when managing a franchise.

Use Work → Resume Work for the selected record, or Send for additional instructions and attachments. Work preserves previous replies, checkpoint evidence and execution context. Stop interrupts active work without deleting artifacts. The app does not interpret its cost ceiling as permission to spend.

## Project phases and evidence

- Phase 1a: research a feasible opportunity; Phase 1b: independently validate the research and requirements. Approval creates or updates the verified record.
- Phase 2: produce the actual deliverable. Software uses exact scoped development and executable verification. Structured adaptive plans use measurable local deliverables and explicitly declared Python unittest, optional pytest (when provisioned in the isolated runtime), doctest, or Node JavaScript/erasable TypeScript tests where applicable. Executable source outputs cannot be accepted as documentation-only milestones.
- Phase 3: perform the approved release or execution milestones. An external delivery needs actual observed evidence, not a draft, simulated result or HTTP acknowledgement.
- Phase 4: complete the approved optimization or marketing milestones. Public products require independently verified release and marketing destinations; financial execution must be confirmed from actual account evidence.
- Finished: all required verified results are retained and a durable completion receipt is created. Progress and revenue are different; finishing work does not establish future income.

Existing independently researched Phase 2–4 records without structured plans can be migrated through Work. A later legacy phase is reopened at Phase 2 only after a successful independent migration; historical results and files remain, idle incompatible tasks are archived, and active work, pending approvals, or uncertain external effects block the migration. No historical proof is fabricated.

## Franchise tasks

Manage Franchise researches and independently reviews the next actions. Finite tasks are saved automatically with deadlines, dependencies and acceptance criteria. Larger opportunities are staged in Create New for owner approval. Work on Tasks processes ready tasks sequentially by deadline. Select an individual task to work on it separately, inspect its history and open its deliverables. Work verifies actual files and declared executable checks; Release requires either the approved local handoff or an independently observed external result. Absorption into franchise history is transactional and preserves files, manifest and receipt.

## External action approval

Open the owning franchise browser from a task awaiting delivery, or the isolated project browser from an active release or marketing milestone. Standalone projects have private per-project profiles, not synthetic franchise records. Navigate to the approved platform and inspect its upload form. The scoped upload menu selects only verified deliverables, binds exact file hashes and the approved domain, and requires owner confirmation before sending. The existing browser protects against replay of identical upload and form attempts. Supported text forms and standard single-file multipart publication forms with visible listing metadata must be explicitly reviewed; the approved target and current verified delivery scope are rechecked before transmission. Integrated software releases may select unchanged independently reviewed build files and a deterministic private ZIP of the exact verified source tree (not a compiled distribution); legacy records without exact build evidence cannot upload files in verified mode. Inspect the real result after delivery, then resume Work. Public target dependencies pause for evidence instead of requiring a redundant manual-completion confirmation; a new Work turn rechecks the actual result. for private account receipts explicitly enable sharing of the relevant page. Public results require direct source observation. A supported upload acknowledgement alone never advances a phase.

Account credentials, payment, publishing, irreversible form submissions, unsupported interfaces and financial transactions must use their existing explicit owner-approval/manual boundaries. There is no generic unattended platform publishing, arbitrary shell, trade execution or permission bypass.

## Isolation and diagnostics

Adaptive project deliverables live in the private controller directory under project-execution/<stable project ID>; franchise task files are retained in their private task folders. Open Work files or the task folder from the selected record. Git-tracked records contain public requirements and safe verification references, not private attachments or account receipts. Binary relay access is bounded, path-scoped and chunked. Supported executable tests use the isolated Linux/WSL sandbox; an unavailable sandbox is a blocker, not a passing test. Models are selected from the authenticated model catalog. The scheduler enforces resource limits and the emergency stop. Resource limits now display sampled host-wide available RAM, its lowest observed value and peak managed concurrency; a configurable RAM floor (default 512 MiB, 0 disables) pauses admission of new AI, browser and graphical work under memory pressure. Existing work is not terminated, and unavailable telemetry does not masquerade as a RAM measurement.

The automated regression suite uses deterministic protocol, browser and execution fixtures, real file validation and sandbox tests where supported. It does not prove live authentication, current third-party platform eligibility, or live delivery. Those require a connected owner runtime and relevant site authorization.

### Live runtime acceptance (explicit owner opt-in)

Run `python -m portfolio_manager.runtime_check` from the checkout to check the actual configured Codex App Server login and model catalog without creating an inference turn. Add `--inference` for a two-turn synthetic prompt that checks selected model/effort and resumes the same thread through a new App Server session. Add `--sandbox` for an actual networkless Python executable check. These diagnostics use disposable private storage, no portfolio records, no external account pages, no publication or payments. They return a nonzero status when any requested check fails. They do not establish third-party platform authorization or test real financial transactions. The full real-world delivery acceptance remains an owner-authorized task in the application.
