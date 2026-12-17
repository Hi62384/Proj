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

Enable **Queue new approved proposals** alongside autonomy and auto-start to put newly approved Phase 2 projects in this franchise's queue with verified phase continuation enabled. Save preferences. The setting does not pick up older work, another franchise's projects or proposals still waiting for approval.

On a task's Work tab, select **Owner** for manual execution, **Assisted** for manual execution with management review, **Manager** for automatic preparation and verification of eligible queued work, or **Removed** to exclude it from the queue while retaining its files. Save queue settings. Manual tasks default to Owner. Automatically reviewed manager tasks default to Manager. Independent tasks can run concurrently subject to shared resources. The franchise's manual batch runs sequentially.

Disabling autonomy stops manager schedules and new dispatches. Existing workers continue. **Pause manager and workers** also requests that this franchise's task and public project workers stop. Nested franchises have their own manager. Emergency Stop remains global.

## Direct manager instructions

In a franchise, choose **Create → Talk → Send instructions to manager**. Use the exact title or ID, without quotes. Examples include `status report`, `pause task Write script`, `resume project VID-001`, `queue project VID-001`, `prioritize task Write script` and `remove task Write script`. Start and resume are immediate. Queue uses the manager's dispatch preferences. Remove only takes the item out of the queue. It preserves files and does not cancel a running worker.

For a request like "Pause my owl video and put the script task first", select **Plan worker changes** in Talk. Review what will be shared with Codex, then check the proposed action and record ID for each change. Cancel to leave workers unchanged. The planner supports up to 12 distinct records per request. Confirmed actions run in order. If a record changes or an action fails, earlier changes stand and the panel shows what ran.

Only your direct input or a confirmed plan uses these commands. Other instructions go through a reviewed management request. For recurring work, scheduled reviews can assign priorities to new tasks and maintain a strategy summary for subsequent research. That summary cannot authorize actions. Standing instructions and the latest independently reviewed public strategy accompany new manager dispatches, including unfinished work. Running workers retain their original instructions. Changes outside approved scope require separate work. For example, adding a second channel can produce a channel setup task and a separate adaptation task for an existing video. The original release plan and evidence remain intact.

## Publishing across platforms

Open **Current Status** and choose **Publishing queue** on a franchise. Manager-controlled external tasks automatically prepare local files and independently verify them before pausing for delivery. A task without a target needs one configured under Work. The queue checks the next release or marketing destination for each eligible project and the verified deliverables of external tasks. A blocked entry explains what still needs attention.

Select a ready destination and choose **Review selected delivery in browser**. Open the approved upload page in the franchise browser. Review the exact file and any submission before approving it. Changed files, destinations or record bindings invalidate the review. Resume verification in Work after delivery. Once the outcome is verified, reopen the queue for the next destination. Never retry an uncertain upload until the original result has been reconciled. The queue does not provide unattended posting or guarantee support for every site's upload controls.

## Unified inbox

Select a franchise and open **Inbox** or **Connections**. Choose **Inbox sources** and **+ Add source**. Give each connection a name and set how often to check it (15 minutes by default, adjustable from 1 to 1,440 minutes).

- **Website notifications** — Paste the direct HTTPS address of a read-only notifications page. For private sites, choose **Sign in to website**, complete sign-in yourself and close that window. Select **Connect source**. Repeat for each page. The franchise's dedicated browser profile retains the site's persistent cookies. Sites that use session-only cookies may require another sign-in. Browsing a site does not subscribe it.
- **Email (IMAP)** — Enter the IMAP host, username, folder and provider-supported password or app password. Select **Connect source**. Repeat for other accounts or folders. The mailbox reader uses TLS, a read-only folder and a bounded preview of up to 30 recent messages. After restarting, pausing the mailbox or turning off autonomy, select that source and enter the password again with **Update and enable**. Credentials stay in memory. Existing one-time checks and previously configured email schedules remain available. Disable the old schedule if you move the mailbox to Inbox sources.
- **Local notification feeds** — For integrations that write notification files, connect this source once per franchise. See the file format below.

Turn on **Current Status → Autonomous manager** for automatic checks. Leave Portfolio Manager running. Checking inbox sources does not require automatic worker dispatch. Select a source to see the last result, request **Check now**, pause checks or disconnect. Disconnecting preserves imported items and the browser profile. Sign out separately to end a website login. To change a page, mailbox address or selector, disconnect it and add its replacement.

The franchise Inbox and Notifications list include new items from all three source types. Review an item, mark it reviewed, save an assignment or choose what excerpt to share for analysis. Repeated checks preserve review state. A message cannot authorize a worker or external action.

### Website compatibility

Checks read up to 50 visible items from a notification list in the main page. Automatic detection looks for notification IDs, common notification classes and list, article or table rows. If necessary, enter a CSS selector that matches **each individual item**, such as `.notice-row`. Use a page dedicated to notifications to avoid unrelated list rows. Stable site IDs identify repeats. Sites without IDs use timestamps and text, so edited items may reappear and identical notices may collapse together.

Checks use the existing isolated browser with network writes blocked. They never click a bell or follow a notification link. Opening a notifications page may itself mark items seen on the site. Query strings, fragments, redirects, sign-in challenges and sites requiring clicks, WebSockets or POST requests to load alerts can prevent collection. Use provider email alerts or a local feed for such sites. Checks wait if the browser is in use or resources are limited. Close the franchise browser after signing in.

## Connections

- **YouTube and TikTok**. In Current Status → Schedules select YouTube channel statistics or TikTok account statistics. Authorize with an existing OAuth access token in the masked session field, enable the schedule, save and select Run now. Use a read-only YouTube token or the TikTok user.info.stats permission. Enter tokens only in the app. Turning off autonomy, stopping the controller or quitting clears session tokens. Reauthorize when a token expires. These read-only checks collect numeric channel statistics. They do not upload videos, retrieve private messages or provide OAuth enrollment. Review the latest snapshot in Schedules. Complete snapshots can be shared via the franchise review dialog for a specific review.
- **Browser**. Use the selected franchise's isolated browser and existing review controls. Signing in does not automatically provide an API integration.
- **Platform notifications**. Choose **Open notification feed folder** and have a trusted local integration write a UTF-8 file named `events.json` in that franchise's directory. Choose **Local notification feeds** in Inbox sources. Older feed schedules remain available in Schedules. Separate integrations can also write files such as `events-youtube.json` and `events-tiktok.json`. Use up to 16 files total, each containing up to 100 entries and at most 64 KiB. Use lowercase letters, digits, underscores or hyphens for the source suffix. Publish complete files by atomic replacement. A malformed file prevents a partial import. Each platform and event ID pair is imported once. Write a new ID for a new event.

```json
[
  {"platform":"Example","id":"video-42-ready","subject":"Processing complete","body":"The preview is ready to review."}
]
```

Notifications are untrusted data. A notification cannot approve an action. The local feed needs a producer and does not subscribe to external platforms by itself. Scheduled connections and automatic manager reviews require autonomy. Explicit manual checks remain available.

## Verification

Run `python -m portfolio_manager.tests.live_manager` from the application environment for the optional live check. It creates a temporary franchise and one local task, checks that a natural language proposal leaves the queue untouched, checks the autonomy gate, then turns the manager off while the independent worker produces a small synthetic artifact. A separate AI turn verifies the output. The test requires the configured authenticated worker runtime. It does not use any real franchise or social account.
