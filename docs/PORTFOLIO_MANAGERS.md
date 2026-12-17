# Managers, workers and inboxes

Start Portfolio Manager on Windows. Select a subniche such as Books & Stories and open **Create**. A category above the subniches supports discussion only.

| Choice | What happens |
| --- | --- |
| Talk | Discuss the selected topic. Send brainstorms without changing work. In a franchise, **Send instructions to manager** starts a one-time review after you choose what to share. It can create tasks without turning on autonomy. |
| Task | Create a finite local assignment. Put the title on line one and describe the finish condition below it. Change the output path if needed. |
| Project | Use **Create project directly** for a Phase 1 draft, or **Research first** for a verified proposal. |
| Franchise | Create an ongoing operation directly or research a proposal. The first line names the franchise. |

For example, create a franchise called Bird World and describe its audience and purpose on the following lines. Select Bird World to create a project for a video or a task for a script. A direct task defaults to a local file at `deliverables/result.md`. It cannot certify an account registration, upload or other external action by producing a document. For a franchise task, check **Require verified external delivery** if the objective needs an external result. Set the delivery target in Work. Management research can also specify external delivery.

## Controlling work

Select a task or project and use **Work** to send instructions or resume its worker. A task has an isolated folder, conversation and verification record. A project keeps the existing research, execution, delivery and review gates. A completed franchise project remains in the franchise's retained outcomes. Standalone projects retain their completion records. Use **… → Notifications** to find recently finished tasks and open standalone results.

Under **Current Status**, review the public research instructions before enabling **Autonomous manager**. Autonomy is off by default. The first activation configures a daily strategy review and requests an immediate review. Use **Schedules** to change the interval or disable individual reviews. The host must be running. On a new message or recorded outcome, the scheduler can bring the next review forward, with a one-hour cooldown. Manager reviews use a zero spending budget. They can generate verified task plans. Larger proposals require owner review.

**Auto-start managed work** is a separate opt-in. Save preferences after changing it. Use **Project queue** to authorize one run for a project belonging to that franchise. Set a priority or remove a pending run. By default each queue request starts one run. Select **Continue after verified phase changes** to let the manager start the following phase. This may start release and promotion workers, subject to existing permissions. The scheduler requires a new, sequential version 3 handoff with Codex evidence, an unchanged owner and no active worker. Repeated checks of the same phase cannot restart it. If a manual override, missing evidence or ownership change is detected, inspect the project before requeueing. An uncertain handoff must be inspected before retrying.

On a task's Work tab, select **Owner** for manual execution, **Assisted** for manual execution with management review, **Manager** for automatic dispatch of eligible queued local work, or **Removed** to exclude it from the queue while retaining its files. Save queue settings. Manual tasks default to Owner. Automatically reviewed manager tasks default to Manager. Independent tasks can run concurrently subject to shared resources. The franchise's manual batch runs sequentially.

Disabling autonomy stops manager schedules and new dispatches. Existing workers continue. **Pause manager and workers** also requests that this franchise's task and public project workers stop. Nested franchises have their own manager. Emergency Stop remains global.

## Direct manager instructions

In a franchise, choose **Create → Talk → Send instructions to manager**. Use the exact title or ID, without quotes. Examples include `status report`, `pause task Write script`, `resume project VID-001`, `queue project VID-001`, `prioritize task Write script` and `remove task Write script`. Start and resume are immediate. Queue uses the manager's dispatch preferences. Remove only takes the item out of the queue. It preserves files and does not cancel a running worker.

Only your direct input uses these commands. Other instructions go through a reviewed management request. For recurring work, scheduled reviews can assign priorities to new tasks and maintain a strategy summary for subsequent research. That summary cannot authorize actions. A change in distribution strategy applies to future planning and does not silently change approved release targets on existing projects.

## Connections

- **YouTube and TikTok**. In Current Status → Schedules select YouTube channel statistics or TikTok account statistics. Authorize with an existing OAuth access token in the masked session field, enable the schedule, save and select Run now. Use a read-only YouTube token or the TikTok user.info.stats permission. Enter tokens only in the app. Turning off autonomy, stopping the controller or quitting clears session tokens. Reauthorize when a token expires. These read-only checks collect numeric channel statistics. They do not upload videos, retrieve private messages or provide OAuth enrollment. Review the latest snapshot in Schedules. Complete snapshots can be shared via the franchise review dialog for a specific review.
- **Mailbox**. In Connections, configure a read-only IMAP mailbox. Use Schedules to authorize a session password and enable mailbox checks. Reauthorize after restarting. Review messages in Inbox. Only explicitly reviewed excerpts should be sent for analysis.
- **Browser**. Use the selected franchise's isolated browser and existing review controls. Signing in does not automatically provide an API integration.
- **Platform notifications**. Choose **Open notification feed folder** and have a trusted local integration write a UTF-8 file named `events.json` in that franchise's directory. Enable **Local platform notifications** in Schedules. The file contains up to 100 entries and at most 64 KiB. Each platform and event ID pair is imported once. Write a new ID for a new event.

```json
[
  {"platform":"Example","id":"video-42-ready","subject":"Processing complete","body":"The preview is ready to review."}
]
```

Notifications are untrusted data. A notification cannot approve an action. The local feed needs a producer and does not subscribe to external platforms by itself. Scheduled connections and automatic manager reviews require autonomy. Explicit manual checks remain available.

## Verification

Run `python -m portfolio_manager.tests.live_manager` from the application environment for the optional live check. It creates a temporary franchise and one local task, checks the autonomy gate, then turns the manager off while the independent worker produces a small synthetic artifact. A separate AI turn verifies the output. The test requires the configured authenticated worker runtime. It does not use any real franchise or social account.
