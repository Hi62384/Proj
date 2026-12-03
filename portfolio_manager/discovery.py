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
    if not isinstance(raw, dict) or not allowed <= set(raw) or set(raw) - allowed - {'deadline_rationale', 'estimated_effort_hours'}:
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
    validate_verified_research(meta, meta, body)
    key = hashlib.sha256(json.dumps([niche, account_title.casefold(), title.casefold()]).encode()).hexdigest()
    return VerifiedProject(key, run_id, niche, title, body, days, cost, raw['priority'],
                           checks, tuple(normalize_platform_tags(raw['platforms'])), rationale.strip(), effort)


def validate_discovery(repo, report, run_id, request, opened, *, bound_account=None):
    """Validate the entire batch before making any account or project changes."""
    try:
        result = json.loads(report)
    except (TypeError, ValueError) as error:
        raise ValueError('Discovery verification must return the requested JSON plan.') from error
    if (not isinstance(result, dict) or set(result) != {'verdict', 'report', 'candidates'} or
            result['verdict'] not in ('GO', 'NO_GO', 'RESEARCH_BLOCKED', 'CONDITIONAL_PROOF_ONLY') or
            not isinstance(result['report'], str) or not result['report'].strip() or
            not isinstance(result['candidates'], list) or len(result['candidates']) > 8):
        raise ValueError('Discovery returned an invalid report or candidate list.')
    if result['verdict'] != 'GO' and result['candidates']:
        raise ValueError('Only independently verified GO discoveries can create records.')
    if result['verdict'] == 'GO' and not result['candidates']:
        raise ValueError('A GO report must include at least one verified opportunity.')
    niches = {row['path']: row for row in load_portfolio(repo / 'business_portfolio')['niches']}
    seen = set()
    cost = Decimal(0)
    validated = []
    for item in result['candidates']:
        if not isinstance(item, dict) or item.get('kind') not in ('project', 'account'):
            raise ValueError('Each discovery candidate must be a project or an account.')
        niche = item.get('niche')
        scope = request['niche']
        if not isinstance(niche, str) or niche not in niches or (
                scope and niche != scope and not niche.startswith(scope + '/')):
            raise ValueError('A candidate lies outside the selected research scope.')
        if bound_account and (item['kind'] != 'project' or bound_account['niche_id'] != niches[niche]['id']):
            raise ValueError('Account research can only add projects in the account’s own niche.')
        if item['kind'] == 'project':
            if set(item) != {'kind', 'niche', 'project'}:
                raise ValueError('Invalid standalone project fields.')
            account = None
            plans = [item['project']]
        else:
            if set(item) != {'kind', 'niche', 'title', 'purpose', 'platforms', 'projects'}:
                raise ValueError('Invalid ongoing account fields.')
            title = _title(item['title'])
            purpose = item['purpose']
            plans = item['projects']
            if not isinstance(purpose, str) or not 1 <= len(purpose.strip()) <= 10_000 or (
                    not isinstance(plans, list) or not 1 <= len(plans) <= 8):
                raise ValueError('An ongoing account needs a purpose and one or more verified starter projects.')
            key = (niche, title.casefold())
            if key in seen:
                raise ValueError('Discovery repeats an ongoing account.')
            seen.add(key)
            account = (title, purpose, normalize_platform_tags(item['platforms']))
        account_title = account[0] if account else bound_account['title'] if bound_account else ''
        projects = [_validate_project(plan, niche, run_id, account_title,
                                      opened, request) for plan in plans]
        for project in projects:
            if project.key in seen:
                raise ValueError('Discovery repeats a project.')
            seen.add(project.key)
            cost += Decimal(project.cost_cad)
        validated.append((niches[niche], account, projects))
    if cost > Decimal(request['budget']):
        raise ValueError('The combined estimated cost exceeds the owner’s planning ceiling.')
    return result['report'], validated


def materialize_discovery(repo, accounts, validated, request, stopped):
    """Commit canonical records one at a time so an interrupted batch can resume."""
    created = []
    account_projects = {}
    if request.get('account_id'):
        _check_private_duplicates(accounts, request['account_id'],
                                  [project for _, _, projects in validated for project in projects])
    for niche, account, projects in validated:
        if stopped():
            raise InterruptedError('Discovery paused before saving the next record.')
        account_id = request.get('account_id')
        if account:
            account_id = accounts.create(niche['id'], *account, reuse_existing=True)
        _check_private_duplicates(accounts, account_id, projects)
        project_ids = []
        for plan in projects:
            if stopped():
                raise InterruptedError('Discovery paused before saving the next project.')
            _check_private_duplicates(accounts, account_id, [plan])
            project = create_project(repo, 'business_portfolio/niches/' + niche['path'], plan.title,
                                     account_id=account_id, accounts=accounts,
                                     window_days=request['days'], discovery=plan)
            created.append(project['id'] + (' (existing)' if project.get('reused') else ''))
            project_ids.append(project['id'])
        if account_id and projects:
            key = (account_id, projects[0].run_id)
            account_projects.setdefault(key, []).extend(project_ids)
    for (account_id, run_id), project_ids in account_projects.items():
        accounts.record_event(account_id, 'discovery:' + run_id, 'research_plan',
                              {'project_ids': project_ids})
    return created
