# Portfolio Manager workflow

See [Managers, workers and inboxes](PORTFOLIO_MANAGERS.md) for the Create tabs, autonomous mode, worker controls and notification setup.

## Research

Open **Research** in the header. **Discover opportunities** starts with the selected subniche when possible. Choose another subniche or the entire portfolio and enter a problem, audience or hypothesis. The planning ceiling and day limit come from the workspace. A blank brief allows open discovery.

- **Standard** combines Phase 1a research with a fresh Phase 1b verification conversation. **Deep** first runs six specialist passes covering opportunity discovery, demand, competing options, finances, feasibility and counterevidence. Up to three can run together within the existing AI capacity. Each needs an inspected citation. Resume reuses finished specialist passes from the same attempt. Deep uses more quota.
- **Stop** interrupts the current run. **Resume** retries a failed or interrupted job. **Research history** shows drafts, sources, specialist reports and rejected attempts. Use **Review proposal** to inspect the exact proposal and initial evidence before accepting or rejecting it. Discovery cannot create records under a category or approve spending or external actions. Scheduled managers keep their existing schedule, scope and dispatch controls. This panel starts no background monitoring.
- **Research library** retains prior reports and dated observations in private controller storage. **Market trends** compares repeated measurements under the same title, kind, scope and niche. Use consistent units. **Competitors** and **Sources** show alternatives and evidence. A confirmed open establishes access only. Read the claim, its limitations and contrary evidence. **Investigate** prepares a fresh brief for you to edit and start.
- **Opportunity database** groups successive findings and distinguishes discovered, investigating, promising, waiting and rejected ideas from independently verified proposals, converted records and documented completions. **Add finding** and **Update finding** keep the original observations. A model can omit metrics or findings. Inspect the full report for context.
- **Predictions vs results** compares the original forecast with an owner-recorded outcome. Choose a forecast, click **Record results**, and enter evidence and a lesson. For a linked project, review logged CAD income, costs and owner time for 30 days from the selected date. Channel observations are shown for interpretation. Confirm the numbers and add any measured build days, visitors, conversion or marketing costs before saving. Blank means unknown. Record a new forecast for a new period. **Lessons learned** preserves the comparison.

### Ranking

Use 30-day revenue conditional on success, the chance of success in percent, total costs including marketing, owner hours and any additional maintenance hours. The table ranks active opportunities by expected CAD contribution per owner hour. It multiplies revenue by success probability and the historical adjustment, subtracts costs, then divides by total hours. Missing core estimates or zero total hours leave the hourly rate blank. The quality tie-breaker averages available 0–5 ratings, reversing competition, AI risk, opportunity cost and maintenance. Unrated factors remain visible.

The adjustment stays at 1 until three distinct ideas in the same scope and niche have measured revenue and a positive expected revenue. It uses the median observed-to-expected revenue ratio capped at 2, weighted against three neutral observations. One idea contributes at most its latest eligible comparison. This heuristic can reflect selection bias. Review the underlying observations before acting.

### Recall, privacy and DevTools

**Research settings** controls default depth, when evidence needs rechecking and how many findings to recall. Zero turns off automatic library recall. Initial research can retrieve short prior leads in the same scope, with changes and gaps. The independent verifier receives the draft and must inspect fresh evidence. Prior findings never count as new page opens.

Owner notes, measured lessons and cross-scope reuse require **Review sharing**. Library findings from a run with attachments or reviewed private franchise evidence also require sharing before automatic recall in the original scope. Inspect the exact excerpt including any paired financial metrics before allowing hosted use in Portfolio chat and other research scopes, including enabled managers. Raw ledger entries and private outcome evidence stay local. **Revoke sharing** changes future snapshots. Already shared messages remain in earlier conversations.

Portfolio chat uses the existing Task Tracker DevTools bridge. It receives headings for up to 150 recently shared observations and can request compact pages of ten findings through `research_search`, `research_context`, `research_compare`, `research_changes`, `research_gaps`, `source_verify`, `opportunity_rank`, `prediction_compare` and `lesson_retrieve`. Source checks here report stored open evidence. Chat rankings use shared estimates without private calibration. `research_save` stages a private note for confirmation. Hosted public research uses the built-in search runtime with local context selection and no file tools.

## Portfolio chat

Open **Portfolio chat** in the header from any view. Each named conversation keeps its own history and draft while switching records. Use **New conversation** for a separate discussion. Try these requests.

- “What needs my attention across all franchises and tasks?”
- “Brainstorm three videos for Bird World.”
- “Start a research chat for Bird World about migration season.”
- “Send ‘Compare the two release options’ to the Launch planning chat.”
- “Turn on autonomous mode for Bird World.”

**View shared context** shows the index sent to hosted Codex. Review it before sending and whenever it changes. It includes private titles, relationships, deadlines, progress, activity and conversation names. Record bodies, other transcripts, inbox contents and account credentials are excluded. The global conversation uses an isolated Codex session with a tool for app source files. Global brainstorming does not start a worker.

For an action, review the proposed target and details, then choose **Confirm action**. A later message supersedes an unused proposal. The manager keeps its saved dispatch and adoption choices. Enabling it starts enabled checks and schedules, with a daily review by default. Disabling it leaves independent workers running.

Research chats on projects and franchises open a planning conversation. Use **Back to portfolio chat** to return. Tasks and niche folders continue in **Create → Talk**. Integrated research is a separate action for eligible Phase 1 projects or project discovery under a subniche or franchise. It uses the current planning ceiling and day limit. Each destination uses its own disclosure rules and history.

### Edit Portfolio Manager from chat

Choose **Model** and **Thinking effort** before sending. The picker uses models and effort levels reported by your Codex login. **Refresh** retries discovery. Preferences are saved locally per chat scope. The portfolio conversations share one preference.

Ask a question such as "Where is the project tree built?" or request an edit such as "Add a shortcut for opening Portfolio chat." Codex can inspect relevant tracked source, tests, UI files, launchers, templates, prompts and documentation in this checkout. It can stage precise replacements and new Portfolio Manager Python modules. It has no general shell or access to private account storage through these tools. Keep credentials out of the source tree.

Click **Review program changes** to inspect the diff before sending another message. **Apply program changes** verifies the original file hashes and checks Python syntax and JSON. Review the code carefully because it runs with your Windows permissions. These checks cannot guarantee correct behavior. Originals are saved under the controller's private `portfolio-manager/program-backups/<turn ID>/` directory. If a change breaks startup, restore each original to its matching checkout path before launching again. Newly created files have no original. Changes stay local until explicitly published.

Standalone Portfolio Manager automatically reopens after applying a change. It waits for active work, dialogs, browser sessions and pending drafts. Save other in-progress settings before applying. The window and global conversation reopen with the new code. The legacy Computer Bridge host needs a manual restart. Enable **Watch local edits** only for a trusted checkout to also run changes to loaded Python modules from other editors. This preference persists locally. Changes from outside chat have no app-generated diff or backup.

### Task Tracker DevTools

Portfolio Manager detects `%USERPROFILE%/Documents/Downloads/TaskTracker Codex/shared_devtools/portfolio.py`. Keep the installed Task Tracker folder intact. A separate local Python process runs the shared version 1 engine. No Task Tracker login or new network service is required.

Portfolio chat shows availability and lists successful DevTools operations below replies. The relay prefers grouped reads, targeted search and compact patches when appropriate. The original relay file tools remain available. Project and task workers receive only their assigned inputs and writable drafts. Verification uses read-only grants and still requires original evidence checks. Research-only sessions and autonomous managers receive no program-editing access. No automatic external action is authorized.

## Start Portfolio Manager on Windows

Run [Setup_Portfolio_Manager.cmd](../Setup_Portfolio_Manager.cmd) once to install dependencies and Chromium. Open [Start_Portfolio_Manager.cmd](../Start_Portfolio_Manager.cmd) to launch the standalone host. The project explorer, research, account browser, worker manager, and existing Portfolio Manager chat tools use the local controller.

For legacy Computer Access, quit the standalone host from its tray menu and run [Start_Computer_Bridge.cmd](../apps/codex_desktop_assistant/Start_Computer_Bridge.cmd). Both launchers use the same private portfolio state and only one controller can run at a time.

## Universal income-opportunity workflow

The portfolio covers all legitimate income sources, not only businesses. The protected niche path selects one of five income models via `business_portfolio/tools/income_models.py`: **product** (digital products/ecommerce/legacy), **content** (Digital Content), **service** (Services and Asset Rental), **investment** (Investing) or **reward** (Alternative Income). All models use the same six active prompt files, same phase IDs and workflow_version 3; the copied prompt includes INCOME_MODEL. Product research and real release/marketing evidence requirements remain unchanged. Other models use equivalent evidence-led research and initial execution requirements, not fictional customers or forced promotional links.

| Phase | Product | Content | Service | Investment | Reward |
|---|---|---|---|---|---|
| 1a/1b | Product, release, marketing research and independent audit | Audience/content, distribution, growth | Offer, delivery, acquisition | Instrument/risk, account/broker, monitoring | Program/reward, eligibility, submission/follow-up |
| 2 | Build and test | Prepare original content | Prepare standardized service | Prepare and verify plan and risk/fees | Prepare permitted entry/deliverable |
| 3 | Release | Authorized publish | Authorized launch/delivery | Explicitly authorized and confirmed initial setup/investment | Authorized participation/submission |
| 4 | Initial marketing | Initial growth/review | Initial acquisition/fulfillment review | Initial monitoring and risk review | Initial outcome/follow-up review |

Non-product Phase 1 records use `record_type: "income_opportunity"` and sections **Stage 1 — Opportunity research**, **Stage 2 — Implementation research**, **Stage 3 — Optimization research**, **Phase 2 — Preparation and verify**, **Phase 3 — Execution**, **Phase 4 — Optimization**. The usual Research, Phase 1b verification, Important data and URLs, and Decisions and work log headings still apply. The three research_verification keys retain their names but mean the three applicable stages. The importer derives the model from the existing protected niche_path and verifies the correct sections, digest, GO and all approvals before advancing. It does not independently verify external claims.

Non-product Phase 4 completion requires a factual description and execution/review evidence plus `--outcome-evidence "work/verification.md"` (a nonempty, unlinked sanitized UTF-8 Markdown/text file under the project's own work/). The durable receipt records the evidence path and SHA-256, not its private contents. Content additionally requires a verified public content/access link; service, investment and reward may have no public sale or marketing link. Existing product completion still requires both verified sale/access and marketing URLs. Never fabricate links or evidence. Completion means the scoped initial setup/execution and review are verified, not future revenue or investment performance; record ongoing monitoring or operating tasks separately, and reopen a project when further verified work is required.

The selected day limit covers research and initial preparation, execution and review, not the period until revenue or investment returns arrive. Spending remains CAD0 unless separately approved. Investing research compares actual fees, risk, capital and horizon, alternatives and adverse scenarios; never automatically place trades or move funds. Accounts, identity verification, publication, customer contact, financial actions and authorized-scope security testing require their actual applicable permissions. No real identity, financial account, customer or private receipt data in the public repo. Keep realized income, actual net profit and unrealized investment changes separate. See [Milestone 1 focus](INCOME_PORTFOLIO_MILESTONE_1.md).

## Create and organize projects

The [Franchise hierarchy](PORTFOLIO_MANAGER_FRANCHISE_REQUIREMENTS.md) extends
the Projects tree. Select a niche and use **Create Project**, **Create Franchise**
or **Research**. From an active project or franchise, use **Create Subproject**
or **Create Subfranchise**. Fill in the optional initial idea before creating the
record. When you move a canonical project or franchise within its niche, its ID
and workspace stay the same.

For a direct subproject that should outlive its parent, enable **Continue after
parent project completes**. Save the private project form if applicable. When
the parent is absorbed, marked work moves to the surviving project or franchise
and keeps its files and history. A direct subproject without this setting must
finish before its parent can complete. The completion record lists relocations.

Select a niche or subniche in **Projects**. The niche offers **New project**, **New niche folder**, and **Delete niche**. It does not display a prompt-copy button. **New project** creates and selects an **Empty project** in Phase 1, with a unique stable ID and a `work/` directory. Project creation and portfolio browser regeneration run off the GUI thread, so the button briefly disables while the rest of the window remains responsive. If the user navigates away, creation does not steal their selection. **New niche folder** asks for a name and creates a subniche under the selected niche. New niche focus defaults to Not Working.

Project entries appear directly under their niche; there is no intermediate `projects` node. The canonical disk layout is:

```text
business_portfolio/niches/<niche>/NICHE.json
business_portfolio/niches/<niche>/<stable-id>-<slug>/project.md
business_portfolio/niches/<niche>/<stable-id>-<slug>/work/
business_portfolio/niches/<niche>/<subniche>/NICHE.json
```

The project folder keeps its record and implementation together. Portfolio Manager presents the record as a leaf directly under the niche and hides that implementation wrapper in the Projects view. All project-owned source, content, assets, builds, tests, release packages and marketing material belong in `work/`. A descriptive project title can change without changing its stable ID or folder path.

**Delete niche** applies equally to a niche or subniche. Its confirmation identifies the subtree and included projects. Confirming moves that whole subtree to ignored `business_portfolio/.local/deleted_niches/` recovery storage, then removes it from the active view. It does not erase historical archives or independent completed-project receipts. Deletion is rejected if another active project would retain a broken parent/related-project reference. Restore recovery folders only after reviewing their original niche path, references and ID collisions; do not blindly merge over newer work.

## Manual fallback and recoverable Delete project

The selected project view includes **Delete project** next to the phase controls. Confirming removes only the selected project from its niche, moving its entire `project.md` plus `work/` to `business_portfolio/.local/deleted_projects/`. Existing completed receipts, history and other projects remain. Deletion is refused if another active project references the target or its files are unsafe. The deleted ID cannot be reused, and failed indexing restores the original directory. Deleting local records does **not** remove a published product or stop external Codex workers.

Codex normally advances execution phases, but owners may manually advance **Phase 2 → 3** or **Phase 3 → 4** if the handoff gets stuck. Manual changes require explicit confirmation, are recorded as an unverified manual override in phase_history, and preserve remaining tasks. Before consequential external actions the next worker must verify unfinished prerequisites. Phase 1 cannot be bypassed with the phase controls; Phase 4 → Complete requires Codex verification and the model-specific completion evidence described above.

## Four phases and the prompt buttons

| Phase | Purpose | Prompt | Forward handoff |
| --- | --- | --- | --- |
| 1 | Complete research, specification, compatibility, release and marketing planning | **Copy research prompt**: Phase 1a new product or existing idea; Phase 1b independent verification | Paste the final verified record once; automatically advances to Phase 2 |
| 2 | Build, test, document and package every accepted compatible version | **Copy build prompt**: Codex /goal | Codex to Phase 3; confirmed unverified manual fallback |
| 3 | Actually release all accepted required versions and verify customer access | **Copy release prompt**: Codex /goal | Codex to Phase 4; confirmed unverified manual fallback |
| 4 | Execute and verify the finite initial marketing campaign | **Copy marketing prompt**: Codex /goal | Codex to Complete with verified evidence and URLs |

Set the **Budget ceiling (CAD)** and **Project day limit** before copying a prompt. Both fields remain available in each active phase and save between sessions. Budget is a planning ceiling, not spending authorization. The default day limit is 21 days for the entire project, not a fresh budget for each stage. Plan feasible scope, preserve deferred/rejected options and reasons, and record real access or review delays.

Current records use workflow_version 3 and working_phase_1 through working_phase_4, then complete. Phase, work state, commercial validation and niche Working are independent.

## Research: two prompts, one paste

1. Select or create a Phase 1 project. Copy Phase 1a (research a new product, or research your existing idea) and send it in ChatGPT.
2. Phase 1a performs **Stage 1 product research and internal verification → Stage 2 release platforms/compatibility research and internal verification → Stage 3 marketing research and internal verification**. Each stage must verify its evidence and resolve material defects before proceeding. Reject failed finalists and investigate viable alternatives rather than forcing GO. Reconcile all accepted variants and plans in one draft. Do not paste the intermediate draft.
3. In the **same ChatGPT chat**, send Phase 1b. It uses the latest Phase 1a draft, independently rechecks all three stages using fresh evidence, corrects material issues, rechecks affected stages and returns the entire final record. Even “Good to go — no substantive changes needed” must include the full record.
4. Copy the final project record once and choose **Paste project text** in Portfolio Manager. The app validates, saves, backs up and automatically advances a valid verified record to Phase 2. A draft, blocked or unverified record stays in Phase 1. A meaningful failure must not be approved just to move forward.
5. Copy the Phase 2 build goal into Codex. Repeat for the separate Phase 3 release and Phase 4 marketing goals after their verified handoffs.

Both ChatGPT responses must begin with a normal chat research/verification report before the single copyable project code block. The Phase 1a report explains candidate selection, evidence and counterfindings for each internal stage; Phase 1b reports fresh searches, new/reopened sources, specific corrections and rechecks, the three stage verdicts, cross-stage budget/schedule and whether import is justified. The project record also retains the detailed evidence ledgers. Copy only the Phase 1b project code block; a missing report or unsupported approval is a reason to continue research, not to paste. The stage-specific source targets are coverage guides, not a clock-based requirement or proof of quality; missing decisive facts prevent approval.

Each research stage retains its original depth: buyer need and complete free/native/AI/paid alternatives, rights and economics, direct and adjacent compatibility and distribution requirements, and audience, positioning, content, permitted channels, conversion and measurable marketing. Every accepted version needs build/test coverage; every accepted destination and marketing tactic needs an actionable execution plan. No research finding proves future sales. If a response ends early, send "continue" in the same chat and resume from its recorded checkpoint.

### What a paste preserves and validates

Paste accepts a complete Markdown record with strict JSON frontmatter, optionally wrapped in one Markdown fence. The body can be reorganized, but existing facts, work, important data/URLs, decisions, registered sources, identity, permissions, financial evidence, workflow and current phase must remain intact. New direct sources go in the body, not invented register IDs.

The prompt supplies BASE_SHA256 for the temporary project_update_base_sha256 field. The final Phase 1b record may declare project_update_phase_1b = "verified" only with all three research_verification entries (phase_1, phase_2, phase_3 = applicable research stages) approved, a GO verdict, a substantive non-draft project and complete researched/verification/execution/ledger sections. The manager checks the exact snapshot, schema and structure, including source URLs; it does not independently validate market claims. Temporary import fields are stripped. Saving and advancement are one transaction; a failure restores the prior record and generated views. The original file bytes are backed up under business_portfolio/.local/project_backups/<ID>/. Work artifacts are untouched. A concurrent or stale record is rejected.

Drag/drop of a complete research file onto its selected project uses the same validation and advancement. Folder import remains a compatibility option and does not assert approval. No paste grants permission to spend or commits/pushes the local record.

## Execution checkpoints and handoffs

At every Phase 2, 3 or 4 checkpoint, Codex writes and reports an honest approximate line such as **Phase 2 completion estimate: 65% (best guess)**. It explains what is complete, what remains and why the estimate fits. For migrated records, append new numbered estimates below the Four-phase workflow migration heading; the earlier estimates belong to the historical numbering. Estimates may change; they are not measured completion evidence. The project record keeps completed and remaining checklists, observed results, blockers and the next action.

Codex records important information as it works: artifact paths, versions/hashes, project/submission IDs, commands, configuration, relevant costs/results and all source, build, preview, live, upload, sale/download, edit/admin, marketing, support and analytics URLs. Each ledger entry states purpose, observed status and verification date; planned links are not labelled live. Preserve retired links as history. Credentials, session tokens and private customer/payment information never belong in the public project file.

After genuinely finishing the current phase, Codex uses the lifecycle command with its actual evidence summary:

```text
python -m portfolio_manager.project_lifecycle set-phase --workflow-version 3 --project "PATH/TO/project.md" --phase working_phase_3 --actor codex --evidence "Actual build and test evidence" --title "Appropriate Product Name"
python -m portfolio_manager.project_lifecycle set-phase --workflow-version 3 --project "PATH/TO/project.md" --phase working_phase_4 --actor codex --evidence "Actual verified release evidence"
python -m portfolio_manager.project_lifecycle set-phase --workflow-version 3 --project "PATH/TO/project.md" --phase complete --actor codex --evidence "Actual verified marketing evidence" --description "Factual product and launch summary" --sale-url "VERIFIED_PRODUCT_URL" --marketing-url "VERIFIED_MARKETING_URL"
```

The optional Phase 2 `--title` changes the display title while retaining the ID and path. For public delivery without a sale page, completion can use `--other-url` instead of `--sale-url`; additional verified URLs can be supplied with repeated flags. These example placeholders must be replaced with real observed URLs. `--actor codex` describes the handoff and is not a credential or permission grant; Codex must actually inspect the work and external results. The UI supports confirmed unverified Phase 2 → 3 and Phase 3 → 4 recovery overrides, but never manually marks Complete. Earlier phases can be reopened for corrections, which also revokes a matching completion receipt when applicable.

Completion creates `business_portfolio/completed_projects/<ID>.json` with the factual description and model-specific verified evidence (product sale/access and marketing links; adaptive outcome evidence reference, and public links where applicable). The Completed Projects view retains that receipt after the original niche/project is removed. Editing or deleting a receipt requires a deliberate filesystem action; niche deletion does not delete it. Unfinished required tasks, pending required releases or inaccessible required marketing evidence remain blockers rather than being recorded as completed.

## Existing-project migration

The version-2 six-phase workflow maps former research Phases 1–3 to Phase 1, build Phase 4 to Phase 2, release Phase 5 to Phase 3, marketing Phase 6 to Phase 4, and Complete to Complete. Version-1 development Phase 2 maps to build Phase 2; launch research Phase 3 maps to research Phase 1; combined execution Phase 4 maps to release Phase 3. Stable paths, work, permission fields, prior evidence and phase history remain intact. Migrated execution estimates are carried forward only from the corresponding old execution phase. The manager also interprets compatible older local-only records and upgrades them on their next save. It does not invent missing research approvals. Historical snapshots and phase references remain historical evidence. Use current copied prompts and the explicit --workflow-version 3 flag; obsolete handoff commands are rejected.

## Open, reconnect and stop controls

In a Codex chat attached to the repository, ask to open Portfolio Manager. The chat uses the existing Computer Bridge `portfolio_open`, passing its project ID or canonical project record path when it already knows the project. The window selects that project, opens the Projects view, and expands the folders to reveal it. Otherwise it preserves the existing selection. The manager cannot independently see what the chat knows; the chat must pass the identifier or select the record. It retrieves this chat's selection with `portfolio_context`, and changes it with `portfolio_select` when requested. Each chat has its own window/selection; selecting a project displays its title in that window, and without a project the full chat identifier is shown. Selecting an item does not start an AI worker. The optional trusted SessionStart hook supplies the private reconnect key automatically; the owner need not enter it. Keep session identity and another chat's selection separate.

Select a project and check **Working on this project** to add it to the **Working projects** list below the tree. Click a listed project to select it in the tree. Its progress bar weighs each of the four phases equally and uses the latest current-phase estimate saved in project.md; when no estimate is recorded, it shows the completed-phase portion and says the current estimate is unavailable. Estimates are best guesses, not proof of completion. The setting is shared between this installation's Portfolio Manager windows and persists across restarts. It is independent of niche Working settings and does not start work or authorize an action.

**AI Only (AFK)** / **Human Available** is shared availability information, not an execution-permission switch. The header's **Resume after stop** uses the existing Computer Bridge resume action. It clears the current stop state without granting permissions or starting a worker. Computer Access and Emergency Stop remain available through the main menu and retain their existing controls.

The Working checkbox on each niche is a shared informational focus flag. Enabling a child enables its ancestors; disable Working descendants before disabling their parent. History & Existing Work preserves prior records; Repository files remains the optional full explorer. These view choices do not authorize actions or alter commercial state.

## Validation and practical limits

Canonical project records and `NICHE.json` files are authoritative; `PROJECT_INDEX.json` / `PROJECT_BROWSER.html` are generated views. Rebuild and validate after edits. The regression workflow also checks the canonical records and regenerated views. Use current test results when reporting changes rather than copying historical test counts.

Current planning/import actions do not authorize spending, ads, account creation, outreach or publication. Actual session authorization and Computer Bridge controls remain authoritative. The nominal CAD100 cumulative planning ceiling is separate from CAD0 default authorized spending. Keep one writer per record, preserve external-effect history and never claim an unrun test or unseen live page was verified.
