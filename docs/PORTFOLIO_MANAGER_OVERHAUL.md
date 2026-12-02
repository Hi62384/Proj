# Portfolio Manager overhaul checkpoint

Development branch `codex/portfolio-manager-overhaul` starts from the live four-phase application. Keep the existing phase gates, browser views, owner approval controls, and scoped worker as the compatibility baseline. The active records and artifact folders remain in place while the new organization is developed.

The first checkpoint adds logical child projects through the existing stable parent ID and supports editable UTC calendar deadlines. The existing catalog validates the parent graph and the project deletion path guards references. New records receive a date from the configured project window. Existing records can receive an owner-supplied deadline without resetting their research or editing their work log.

Ongoing accounts are stored locally in the coordinator database. A niche can create and list planning accounts. The history table supports stable event IDs and compares repeated payloads so later account management can retry safely. Account creation is a local planning action.

The taxonomy migration still requires a complete mapping of current paths and niche IDs, a reviewable dry run, verified backups, and tests that exercise both rollback and stable workspace reconnects. Account ownership, account absorption, filters, and account-specific runtime and communications still require implementation.

The existing worker uses the official Codex App Server. The [official protocol](https://learn.chatgpt.com/docs/app-server) documents managed ChatGPT authentication and persistent threads. The installed CLI reports version 0.162.1. This does not verify that a new integrated conversation or graphical worker runs on this host. The existing Windows isolation prototype documents failed App Server startup under a restricted AppContainer. Continue with disposable fixtures and independently verify cancellation, local write boundaries, and account-profile isolation before enabling background features.
