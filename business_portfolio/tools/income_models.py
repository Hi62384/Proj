"""Stable income-model routing for the existing four-phase workflow.

The protected niche path, never imported planning text, selects the contract.
No model, phase or completion receipt grants financial/external authorization.
"""
from __future__ import annotations

import re

PRODUCT = "product"
CONTENT = "content"
SERVICE = "service"
INVESTMENT = "investment"
REWARD = "reward"

def income_model(metadata: dict) -> str:
    path = str(metadata.get("niche_path", ""))
    category = path.split("/", 1)[0]
    if category == "investing":
        return INVESTMENT
    if category in {"digital-content", "audience-and-content"}:
        return CONTENT
    if category in {"services", "paid-work"} or path == "alternative-income/asset-rental" or path.startswith("alternative-income/asset-rental/"):
        return SERVICE
    if category in {"alternative-income", "other-income"}:
        return REWARD
    # Includes digital products, ecommerce, and legacy/custom niches.
    return PRODUCT

PRODUCT_HEADINGS = (
    "### Stage 1 — Product research",
    "### Stage 2 — Release research",
    "### Stage 3 — Marketing research",
    "## Phase 2 — Build",
    "## Phase 3 — Release",
    "## Phase 4 — Marketing",
)
ADAPTIVE_HEADINGS = (
    "### Stage 1 — Opportunity research",
    "### Stage 2 — Implementation research",
    "### Stage 3 — Optimization research",
    "## Phase 2 — Preparation",
    "## Phase 3 — Execution",
    "## Phase 4 — Optimization",
)

def research_sections(metadata: dict) -> tuple[str, ...]:
    headings = PRODUCT_HEADINGS if income_model(metadata) == PRODUCT else ADAPTIVE_HEADINGS
    return ("## Phase 1 — Research", *headings[:3], "## Phase 1b verification",
            *headings[3:], "## Important data and URLs", "## Decisions and work log")

def research_patterns(metadata: dict) -> tuple[str, ...]:
    """Allow the same dash/whitespace variants as the legacy importer."""
    patterns = []
    for heading in research_sections(metadata):
        hashes, title = heading.split(" ", 1)
        if " — " in title:
            first, rest = title.split(" — ", 1)
            pattern = re.escape(first) + r"[ \t]*[-—:][ \t]*" + re.escape(rest)
        else:
            pattern = re.escape(title)
        patterns.append("^" + hashes + r"[ \t]+" + pattern + r"\b")
    return tuple(patterns)

def display_phase(metadata: dict, phase: str) -> str:
    labels = {
        "working_phase_1": "Phase 1 · Research",
        "working_phase_2": "Phase 2 · Build & test",
        "working_phase_3": "Phase 3 · Release",
        "working_phase_4": "Phase 4 · Marketing",
        "complete": "Complete · Verified",
    }
    if income_model(metadata) != PRODUCT:
        labels.update({
            "working_phase_2": "Phase 2 · Preparation & verification",
            "working_phase_3": "Phase 3 · Execution",
            "working_phase_4": "Phase 4 · Optimization & monitoring",
            "complete": "Complete · Verified initial scope",
        })
    return labels[phase]

def adaptive_draft_body(title: str, niche_title: str, metadata: dict) -> str:
    model = income_model(metadata)
    stages = {
        CONTENT: (
            "Compare original audience opportunities, alternatives, actual audience evidence, rights, monetization economics and ongoing production effort.",
            "Verify accessible publication ecosystems, formats, eligibility, fees, rights, review and initial content delivery.",
            "Verify audience acquisition, retention, production cadence, measurement and finite launch experiments.",
            "Prepare and verify the original content, formats, production workflow and initial measurement plan.",
            "Publish accepted content only with actual authorization; verify access and eligibility separately.",
            "Execute approved initial growth experiments and record performance and ongoing operating plan.",
        ),
        SERVICE: (
            "Compare real buyer needs, complete free/AI/paid alternatives, pricing, margin, workload and recurring delivery.",
            "Verify marketplace/direct delivery access, permitted tools, contracts, rights, payout and privacy.",
            "Verify acquisition, repeatable fulfillment, support, capacity, costs and stop criteria.",
            "Prepare and test the standardized service, deliverables and proof/sample.",
            "Launch the authorized offering or delivery route and verify actual access; do not invent orders.",
            "Verify the initial acquisition and fulfillment review; record ongoing workload and results.",
        ),
        INVESTMENT: (
            "Compare credible instruments and cash/no-invest alternatives; verify risk, historical returns, fees, diversification, capital needs and horizon.",
            "Verify Canadian brokerage/account eligibility, current fees, taxes, liquidity, insurance as applicable and safe funding/implementation requirements.",
            "Verify contribution/reinvestment, monitoring, risk limits, adverse scenarios and realized versus unrealized return tracking.",
            "Prepare and verify a suitability-dependent investment plan, official documents, fee/risk calculations and owner-approval checklist; do not trade.",
            "Recheck prerequisites and verify only actual explicitly authorized setup or investment; pending required financial actions remain blocked.",
            "Verify initial position/setup and monitoring, actual costs and return categories, risk/review rules and ongoing plan; never trade automatically.",
        ),
        REWARD: (
            "Compare legitimate eligible programs, reward evidence, alternatives, chance of success, feasibility and zero-award downside.",
            "Verify program scope, eligibility, deadline, permitted AI/tools, rights, review and payout rules.",
            "Verify bounded effort, quality, follow-up, repeatability and stopping rules.",
            "Prepare and test the permitted deliverable/entry and rule compliance.",
            "Submit or participate only within explicit authorization and program scope; record actual status.",
            "Verify submission/delivery, review and follow-up; record actual award status separately.",
        ),
    }[model]
    return f"""# {title}

## Opportunity brief

This is an empty planning record in {niche_title} (income model: {model}). Research a worthwhile income opportunity or supply an existing idea. No research, execution, income or financial authorization is claimed.

## Delivery window

Plan research, preparation, authorized initial execution and finite initial review within the shared project day limit. Longer-term growth or returns are not required within that window. Planning is not permission to spend, create accounts, publish, contact people, or transact.

## Phase 1 — Research

### Stage 1 — Opportunity research

- [ ] {stages[0]}
- [ ] Independently challenge the strongest finalist and record evidence and downside before Stage 2.

### Stage 2 — Implementation research

- [ ] {stages[1]}
- [ ] Independently verify the implementation matrix and reconcile earlier findings.

### Stage 3 — Optimization research

- [ ] {stages[2]}
- [ ] Verify the finite initial review, ongoing plan and all shared dependencies.

## Phase 1b verification

- [ ] Independently recheck all three research stages using fresh direct evidence.
- [ ] Return the full record; only a verified GO with all three checks approved advances.

## Phase 2 — Preparation and verify

- [ ] {stages[3]}

## Phase 3 — Execution

- [ ] {stages[4]}

## Phase 4 — Optimization

- [ ] {stages[5]}

## Important data and URLs

No evidence or operational data has been recorded. Preserve dated public sources, safe evidence references and sanitized results. Never store private identity, banking, customer, account or credential information here.

## Decisions and work log

Created empty planning record; no income or external action claimed. Next: copy Phase 1a.
"""
