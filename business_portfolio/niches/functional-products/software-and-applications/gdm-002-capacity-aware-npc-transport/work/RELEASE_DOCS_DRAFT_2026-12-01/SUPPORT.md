# Support and maintenance — internal decision draft

**INTERNAL DRAFT — NOT A CUSTOMER POLICY.** Do not publish, promise, or imply support obligations from this document. Owner decisions and destination-specific review are required.

## Fields to decide before release

| Topic | Current state | Owner decision needed |
|---|---|---|
| Support contact/channel | None established | Name a monitored email, issue tracker, or other real channel; verify access and privacy settings. |
| Eligible requesters | Undefined | Decide whether support is limited to a licensee/purchaser and how organizations/team seats are handled. |
| Included support scope | Undefined | Decide whether reports cover installation, documented API behavior, reproducible defects, compatibility triage, or integration advice. Do not imply custom development or debugging of arbitrary games unless explicitly included. |
| Response expectation | None established | State actual business-day/time-zone expectations or say no response time is guaranteed. Do not invent an SLA. |
| Support period | None established | Choose a start event and end date/duration, or no included support period. |
| Updates/maintenance | None established | Decide whether updates are included, for how long, and whether compatibility updates are promised. |
| Refunds/cancellations | None established | Reconcile the selected destination's rules with applicable consumer law and the actual customer terms. |
| Supported versions/platforms | No owner commitment | Decide after exact final-package testing; current exact-candidate evidence is Windows x86-64 on Godot 4.4.1, 4.5.1, 4.5.2, 4.6.3 and 4.7.2; a separate 42-scenario synthetic integration suite passed on 4.5.2, 4.6.3 and 4.7.2. Final-file testing is still required. |

## Draft troubleshooting intake

If support is approved, ask the reporter for the add-on release/version, Godot version and operating system; the smallest sanitized configuration; exact call/event sequence; expected and actual result; a relevant sanitized log excerpt; and steps to reproduce. Tell reporters not to send credentials, customer data, private saves, or unrelated project source. Retain only the information needed to investigate under the final privacy/support policy.

The add-on coordinates passenger-journey state; it does not provide host-game movement, collision avoidance, arbitrary scene persistence or production crowd behavior. A useful report should distinguish a coordinator response from the host game's physical movement and safety checks.

## Release gate

Do not include this file in a customer package. After the owner selects real support/update/refund terms and the selected destination and applicable law are reviewed, replace this decision draft with concise, approved customer wording. Recheck every contact, response, duration and service promise against actual operational capacity before release.
