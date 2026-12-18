"""Validate and materialize independently verified public discovery plans."""
from dataclasses import dataclass
from decimal import Decimal
import hashlib
import json
import math
import re
import unicodedata
from urllib.parse import urlsplit

from business_portfolio.tools.build_browser import load_portfolio
from business_portfolio.tools.income_models import PRODUCT, income_model
from business_portfolio.tools.project_ownership import account_owner
from business_portfolio.tools.project_workflow import phase_of
from .accounts import normalize_platform_tags
from .project_management import _title, create_project
from .project_update import validate_verified_research


@dataclass(frozen=True)
class VerifiedProject:
    key: str
    run_id: str
    niche_path: str
    title: str
    body: str
    due_days: int
    cost_cad: str
    priority: str
    checks: dict
    platforms: tuple
    deadline_rationale: str = ''
    estimated_effort_hours: float | None = None
    execution_targets: dict | None = None
    phase_plan: dict | None = None


@dataclass(frozen=True)
class PriorityChange:
    project_id: str
    before: str
    after: str


def _title_key(title):
    return ' '.join(unicodedata.normalize('NFKC', title).split()).casefold()


def _check_private_duplicates(accounts, account_id, projects):
    """Check locally without sending private project titles to the research model."""
    coordinator = accounts.coordinator
    if not account_id or coordinator.db_path.is_relative_to(coordinator.repo):
        return
    with coordinator._database() as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='private_account_projects'").fetchone():
            return
        existing = {_title_key(row['title']) for row in db.execute('''SELECT title FROM private_account_projects
                    WHERE account_id=? AND state != 'complete' ''', (account_id,))}
    if any(_title_key(project.title) in existing for project in projects):
        raise ValueError('A proposed project matches an active private project in this account. Review existing work before creating it.')


def cited_source_urls(text):
    cited = set()
    for value in re.findall(r'https?://[^\s<>)"\\]+', text):
        try:
            url = urlsplit(value.rstrip('.,;]'))
            if url.hostname and not url.username and not url.password:
                cited.add(url._replace(query='', fragment='').geturl())
        except ValueError:
            continue
    return cited


def _validate_project(raw, niche, run_id, account_title, opened, request):
    allowed = {'title', 'body', 'deadline_days', 'cost_cad', 'priority', 'checks', 'platforms'}
    if not isinstance(raw, dict) or not allowed <= set(raw) or set(raw) - allowed - {'deadline_rationale', 'estimated_effort_hours', 'execution_targets', 'phase_plan'}:
        raise ValueError('Each verified project must contain exactly the requested plan fields.')
    title = _title(raw['title'])
    body = raw['body']
    days, cost = raw['deadline_days'], raw['cost_cad']
    rationale = raw.get('deadline_rationale', '')
    effort = raw.get('estimated_effort_hours')
    if effort is not None and (type(effort) not in (int, float) or not math.isfinite(effort)
                               or not 0 < effort <= 100000):
        raise ValueError('Estimated effort must be a positive finite number of hours, or null if unknown.')
    if not isinstance(rationale, str) or len(rationale) > 1200:
        raise ValueError('Deadline rationale must be at most 1,200 characters.')
    if not isinstance(body, str) or not 80 <= len(body) <= 150_000:
        raise ValueError('Include a complete public project plan.')
    if type(days) is not int or not 1 <= days <= request['days']:
        raise ValueError('The verified deadline exceeds the owner’s project day limit.')
    if not isinstance(cost, str) or not re.fullmatch(r'\d{1,10}(?:\.\d{1,2})?', cost):
        raise ValueError('Use a nonnegative CAD cost string with up to two decimal places.')
    if raw['priority'] not in ('P1', 'P2', 'P3'):
        raise ValueError('Choose priority P1, P2, or P3.')
    if not cited_source_urls(body).intersection(opened):
        raise ValueError('Each proposed project must cite a source opened in independent verification.')
    checks = raw['checks']
    meta = {'title': title, 'niche_path': niche, 'draft': False, 'research_verdict': 'GO',
            'research_verification': checks,
            'record_type': 'product_candidate' if income_model({'niche_path': niche}) == PRODUCT
            else 'income_opportunity'}
    if raw.get('execution_targets') is not None:
        from .public_execution import validate_targets
        meta['execution_targets'] = validate_targets(raw['execution_targets'])
    if raw.get('phase_plan') is not None:
        from .adaptive_plan import validate_plan
        meta['phase_plan'] = validate_plan(raw['phase_plan'], income_model(meta))
    validate_verified_research(meta, meta, body)
    key = hashlib.sha256(json.dumps([niche, account_title.casefold(), title.casefold()]).encode()).hexdigest()
    return VerifiedProject(key, run_id, niche, title, body, days, cost, raw['priority'],
                           checks, tuple(normalize_platform_tags(raw['platforms'])), rationale.strip(), effort, meta.get('execution_targets'), meta.get('phase_plan'))


def validate_discovery(repo, report, run_id, request, opened, *, bound_account=None):
    """Validate the entire batch before making any account or project changes."""
    try:
        result = json.loads(report)
    except (TypeError, ValueError) as error:
        raise ValueError('Discovery verification must return the requested JSON plan.') from error
    if (not isinstance(result, dict) or set(result) - {'priority_updates'} != {'verdict', 'report', 'candidates'} or
            result['verdict'] not in ('GO', 'NO_GO', 'RESEARCH_BLOCKED', 'CONDITIONAL_PROOF_ONLY') or
            not isinstance(result['report'], str) or not result['report'].strip() or
            not isinstance(result['candidates'], list) or len(result['candidates']) > 8):
        raise ValueError('Discovery returned an invalid report or candidate list.')
    mode = request.get('creation_mode', 'auto')
    if mode in {'project', 'franchise'} and result['verdict'] == 'GO':
        candidates = result['candidates']
        if (len(candidates) != 1 or not isinstance(candidates[0], dict)
                or candidates[0].get('kind') != mode or 'parent' in candidates[0]
                or result.get('priority_updates')):
            raise ValueError('The proposal must contain exactly one selected creation type.')
    updates = result.get('priority_updates', [])
    if not isinstance(updates, list) or len(updates) > 30 or (updates and not bound_account):
        raise ValueError('Only a franchise management review can propose priority updates.')
    if result['verdict'] != 'GO' and (result['candidates'] or updates):
        raise ValueError('Only independently verified GO discoveries can create records.')
    if result['verdict'] == 'GO' and not (result['candidates'] or updates):
        raise ValueError('A GO report must include at least one verified opportunity.')
    catalog = load_portfolio(repo / 'business_portfolio')
    niches = {row['path']: row for row in catalog['niches']}
    parent_project = request.get('parent_project')
    if parent_project:
        parent_record = next((row for row in catalog['records'] if row['id'] == parent_project), None)
        if (not parent_record or parent_record.get('privacy') != 'public'
                or parent_record['niche_path'] != request['niche'] or phase_of(parent_record) == 'complete'):
            raise ValueError('The selected parent project is no longer active in this niche.')
    seen = set()
    cost = Decimal(0)
    validated = []
    references = {}
    identities = {}
    for item in result['candidates']:
        if not isinstance(item, dict) or item.get('kind') not in ('project', 'franchise', 'account'):
            raise ValueError('Each discovery candidate must be a project or a franchise.')
        niche = item.get('niche')
        scope = request['niche']
        if not isinstance(niche, str) or niche not in niches or (
                scope and niche != scope and not niche.startswith(scope + '/')):
            raise ValueError('A candidate lies outside the selected research scope.')
        if request.get('library_discovery') and not niches[niche].get('parent'):
            raise ValueError('Only a subniche may receive a new opportunity.')
        if parent_project and niche != scope:
            raise ValueError('Parent project research must stay in its exact niche.')
        if bound_account and bound_account['niche_id'] != niches[niche]['id']:
            raise ValueError('Franchise research can only add work in the franchise’s own niche.')
        ref = item.get('ref')
        parent = item.get('parent')
        if ('ref' in item and (not isinstance(ref, str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,64}', ref)
                               or ref in references)):
            raise ValueError('Each candidate reference must be unique.')
        if 'parent' in item and (not isinstance(parent, str) or references.get(parent) != niche):
            raise ValueError('A nested candidate must reference an earlier candidate in the same niche.')
        fields = set(item) - {'ref', 'parent'}
        if item['kind'] == 'project':
            if fields != {'kind', 'niche', 'project'}:
                raise ValueError('Invalid standalone project fields.')
            account = None
            plans = [item['project']]
        else:
            if fields != {'kind', 'niche', 'title', 'purpose', 'platforms', 'projects'}:
                raise ValueError('Invalid franchise fields.')
            title = _title(item['title'])
            purpose = item['purpose']
            plans = item['projects']
            if not isinstance(purpose, str) or not 1 <= len(purpose.strip()) <= 10_000 or (
                    not isinstance(plans, list) or len(plans) > 8):
                raise ValueError('A franchise needs a purpose and up to eight starter projects.')
            key = (niche, parent, title.casefold())
            if key in seen:
                raise ValueError('Discovery repeats a franchise.')
            seen.add(key)
            account = (title, purpose, normalize_platform_tags(item['platforms']))
        # A run ID and model-chosen ref are transport identifiers, not identity.
        # Stable structural lineage prevents a fresh review from recreating work
        # and keeps equal task names under different parents separate.
        account_title = account[0] if account else bound_account['id'] if bound_account else ''
        if account and bound_account:
            account_title = bound_account['id'] + '/' + account_title
        if parent_project:
            account_title = json.dumps([parent_project, account_title], ensure_ascii=False)
        if parent:
            account_title = json.dumps([identities[parent], account_title], ensure_ascii=False)
        projects = [_validate_project(plan, niche, run_id, account_title,
                                      opened, request) for plan in plans]
        for project in projects:
            if project.key in seen:
                raise ValueError('Discovery repeats a project.')
            seen.add(project.key)
            cost += Decimal(project.cost_cad)
        if ref is not None:
            references[ref] = niche
            identities[ref] = (json.dumps(['franchise', account_title], ensure_ascii=False)
                               if account else projects[0].key)
        validated.append((niches[niche], account, projects, ref, parent))
    if cost > Decimal(request['budget']):
        raise ValueError('The combined estimated cost exceeds the owner’s planning ceiling.')
    if updates:
        if not cited_source_urls(result['report']).intersection(opened):
            raise ValueError('Priority changes require a report with independently inspected evidence.')
        records = {row['id']: row for row in catalog['records']}
        ids = set()
        for update in updates:
            if not isinstance(update, dict) or set(update) != {'project_id', 'before', 'after'}:
                raise ValueError('A priority update requires project ID, previous priority and proposed priority.')
            ident, before, after = (update[key] for key in ('project_id', 'before', 'after'))
            project = records.get(ident) if isinstance(ident, str) else None
            if (not project or project.get('privacy') != 'public' or ident in ids or phase_of(project) == 'complete'
                    or account_owner(project, records) != bound_account['id']
                    or before not in ('P1', 'P2', 'P3') or after not in ('P1', 'P2', 'P3')
                    or project['priority'] not in (before, after)):
                raise ValueError('A priority update is outside the franchise scope or based on stale project data.')
            ids.add(ident)
            validated.append(PriorityChange(ident, before, after))
    return result['report'], validated


def materialize_discovery(repo, accounts, validated, request, stopped):
    """Commit canonical records one at a time so an interrupted batch can resume."""
    created = []
    account_projects = {}
    resolved = {}
    updates = [entry for entry in validated if isinstance(entry, PriorityChange)]
    validated = [entry for entry in validated if not isinstance(entry, PriorityChange)]
    if request.get('account_id'):
        _check_private_duplicates(accounts, request['account_id'],
                                  [project for _, account, projects, *_ in validated
                                   if account is None for project in projects])
    for niche, account, projects, *placement in validated:
        if stopped():
            raise InterruptedError('Discovery paused before saving the next record.')
        account_id = request.get('account_id')
        ref, parent_ref = placement or (None, None)
        parent_project = request.get('parent_project')
        if parent_ref:
            kind, parent_id = resolved[parent_ref]
            if kind == 'project':
                parent_project, account_id = parent_id, None
            else:
                account_id = parent_id
                parent_project = None
        if account:
            account_id = accounts.create(niche['id'], *account, reuse_existing=True,
                                         parent_id=parent_project or account_id)
            if ref:
                resolved[ref] = ('franchise', account_id)
            created.append(account_id)
            parent_project = None
        _check_private_duplicates(accounts, account_id, projects)
        project_ids = []
        for plan in projects:
            if stopped():
                raise InterruptedError('Discovery paused before saving the next project.')
            _check_private_duplicates(accounts, account_id, [plan])
            project = create_project(repo, 'business_portfolio/niches/' + niche['path'], plan.title,
                                     account_id=account_id, accounts=accounts,
                                     parent_project=parent_project,
                                     window_days=request['days'], discovery=plan)
            created.append(project['id'] + (' (existing)' if project.get('reused') else ''))
            project_ids.append(project['id'])
            if ref and not account:
                resolved[ref] = ('project', project['id'])
        if account_id and projects:
            key = (account_id, projects[0].run_id)
            account_projects.setdefault(key, []).extend(project_ids)
    for (account_id, run_id), project_ids in account_projects.items():
        accounts.record_event(account_id, 'discovery:' + run_id, 'research_plan',
                              {'project_ids': project_ids})
    if updates:
        from .project_management import apply_management_priority
        for update in updates:
            if stopped():
                raise InterruptedError('Management paused before applying the next priority update.')
            apply_management_priority(repo, request['account_id'], update)
            created.append(update.project_id + ' (priority ' + update.after + ')')
    return created
