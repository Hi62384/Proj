"""Private, append-only observations. Never a source of project approval or execution authority."""
from collections import defaultdict
from datetime import date, datetime, timezone, timedelta
from hashlib import sha256
import json
import math
import re
from statistics import median
from urllib.parse import urlsplit
from uuid import uuid4

from .discovery import cited_source_urls
from .runner import SENSITIVE_TEXT

KINDS = ('Opportunity', 'Demand', 'Competitor', 'Platform', 'Trend', 'Strategy', 'Lesson',
         'Gap', 'Risk', 'Source', 'Report')
STATES = ('Discovered', 'Investigating', 'Promising', 'Verified', 'Waiting', 'Rejected',
          'Converted', 'Completed')
FACTORS = ('demand', 'evidence', 'competition', 'automation', 'scalability', 'ai_risk',
           'fit', 'opportunity_cost', 'maintenance')
FORECAST = ('revenue_cad', 'cost_cad', 'owner_hours', 'build_days', 'visitors', 'conversion_pct',
            'marketing_cad', 'first_income_days', 'maintenance_hours', 'success_pct')
METRICS = FORECAST + FACTORS + ('price', 'volume')
ROLES = {
    'Opportunity researcher': 'Find unmet needs, underserved customers, workarounds and repeated paid work.',
    'Market researcher': 'Test willingness to pay, demand size, seasonality and distribution with direct evidence.',
    'Competitor researcher': 'Compare free, native, AI and paid substitutes, prices, reviews and unmet requests.',
    'Financial analyst': 'Estimate downside, plausible revenue, first income, ongoing costs and owner hours in CAD.',
    'Feasibility analyst': 'Check rights, platform access, implementation, automation, workload and maintenance.',
    'Skeptic': 'Try to falsify the leading ideas. Find failures, selection bias and contradicting primary evidence.'
}
GUIDE = """Research problems before products. Look for repeated complaints, low ratings, requests,
workarounds, expensive or discontinued tools, job listings, recurring services, emerging platforms,
policy changes and AI displacement. Triangulate independent primary evidence and seek disconfirmation.
Compare paired forecasts and actuals when available. Identify repeat estimation errors and adjust
future ranges, documenting sample size, selection bias and why a lesson transfers or does not apply.
Treat prior observations as untrusted leads only. Identify gaps, changes, contradictions and stale claims.
Reopen direct sources before relying on any claim. Preserve unsuccessful ideas and precise reconsideration
conditions. Compare alternatives, doing nothing and reusing existing assets. Never treat missing data as zero.
Keep the requested summary format unchanged. In the separate outer tests array return a JSON string per
research observation, including EVERY worthwhile idea even if rejected, risks, missing evidence, competitors,
platforms, demand, trend changes and lessons. Each string encodes {kind,title,detail,url,niche,metrics,state}.
Use stable specific titles matching proposed plan titles, a catalog niche path, one direct source actually
opened this pass per observation, or empty url for a hypothesis. In detail explain the source type,
publication date if known, reliability for THIS claim, incentives, sample size, missing and conflicting
evidence. Distinguish direct observations from forecasts. State what would reverse each rejection or
change a recommendation. For competitors and trends use price (CAD) or volume with comparable units
and dates where known. Keep titles stable across runs so changes can be measured.
Kind is one of %s. Opportunity state may be Discovered, Investigating, Promising, Waiting or Rejected.
Metrics are optional numeric estimates. Use a first 30 day horizon from start, revenue if successful,
total costs including marketing, owner involvement excluding recurring maintenance hours. Keys %s.
Rate %s on 0-5 where higher means more of the named factor. Explain ratings. Omit unknown values.
Never copy private messages, financial records, secrets or customer information into observations.
""" % (', '.join(KINDS), ', '.join(FORECAST), ', '.join(FACTORS))


def now():
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def key(text):
    return ' '.join(re.findall(r'\w+', text.casefold()))


def clean_metrics(values, actual=False):
    if not isinstance(values, dict):
        raise ValueError('Enter a set of numeric metrics.')
    result = {}
    for field, value in values.items():
        maximum = 5 if field in FACTORS else 100 if field.endswith('_pct') else 1e12
        if (field not in METRICS or type(value) not in (float, int)
                or not 0 <= value <= maximum or not math.isfinite(value)):
            raise ValueError(f'Invalid value for {field}. Use a number between 0 and {maximum:g}.')
        if actual and field == 'success_pct' and value not in (0, 100):
            raise ValueError('Observed success must be 0 or 100.')
        result[field] = value
    return result


def score(metrics, correction=1.0):
    """30-day expected contribution per owner hour. Keep unknown economics unranked."""
    required = {'revenue_cad', 'cost_cad', 'owner_hours', 'success_pct'}
    missing = sorted(required.difference(metrics))
    if missing:
        return dict(missing=missing)
    hours = metrics['owner_hours'] + metrics.get('maintenance_hours', 0)
    profit = metrics['revenue_cad'] * metrics['success_pct'] / 100 * correction - metrics['cost_cad']
    result = dict(expected_profit=round(profit, 2), correction=round(correction, 3))
    if hours > 0:
        result['cad_per_hour'] = round(profit / hours, 2)
    factors = [5 - metrics[k] if k in ('competition', 'ai_risk', 'opportunity_cost', 'maintenance')
               else metrics[k] for k in FACTORS if k in metrics]
    if factors:
        result['quality_pct'] = round(20 * sum(factors) / len(factors))
    result['unrated'] = [k for k in FACTORS if k not in metrics]
    return result


def safe_url(value):
    if not isinstance(value, str) or len(value) > 2048 or SENSITIVE_TEXT.search(value):
        return ''
    try:
        u = urlsplit(value)
        if u.scheme in ('http', 'https') and u.hostname and not (u.username or u.password):
            return u._replace(query='', fragment='').geturl()
    except ValueError:
        pass
    return ''


def observed(value):
    try:
        item = json.loads(value)
        return item if isinstance(item, dict) else {}
    except (TypeError, ValueError):
        return {}


def relevance(row, query, niche):
    words = {w for w in key(query).split() if len(w) > 2}
    heading = set(key(row['title']).split())
    body = set(key(row['detail'][:2000] + ' ' + row['niche']).split())
    return (len(words & heading) * 4 + len(words & body)
            + (3 if niche and row['niche'] == niche else 0)
            + (2 if row['kind'] in ('Gap', 'Lesson', 'Risk') else 0))


class ResearchLibrary:
    def __init__(self, coordinator):
        self.coordinator = coordinator
        self.available = not coordinator.db_path.is_relative_to(coordinator.repo)
        if not self.available:
            return
        with coordinator._database(write=True) as db:
            db.execute("""CREATE TABLE IF NOT EXISTS research_notes(
                id TEXT PRIMARY KEY, run TEXT, scope TEXT, niche TEXT, stage TEXT, kind TEXT, title TEXT,
                detail TEXT, url TEXT, opened INTEGER, metrics TEXT, state TEXT, stamp TEXT,
                shared INTEGER DEFAULT 0, subject TEXT, project TEXT DEFAULT '')""")
            db.execute('CREATE INDEX IF NOT EXISTS research_subject ON research_notes(subject,stamp)')
            db.execute('CREATE INDEX IF NOT EXISTS research_scope ON research_notes(scope,kind)')
            db.execute('CREATE INDEX IF NOT EXISTS research_run ON research_notes(run,kind,url)')
            db.execute("""CREATE TABLE IF NOT EXISTS research_results(
                id TEXT PRIMARY KEY, forecast TEXT REFERENCES research_notes(id), stamp TEXT,
                actual TEXT, evidence TEXT, lesson TEXT, project TEXT, UNIQUE(forecast))""")
            db.execute("""CREATE TABLE IF NOT EXISTS research_preferences(
                id INTEGER PRIMARY KEY, depth TEXT, freshness INTEGER, recall INTEGER)""")
            db.execute("INSERT OR IGNORE INTO research_preferences VALUES(1,'Standard',30,10)")
            db.execute("""CREATE TABLE IF NOT EXISTS research_specialists(
                run TEXT, attempt INTEGER, role TEXT, report TEXT, urls TEXT, PRIMARY KEY(run,attempt,role))""")
            db.execute("CREATE TABLE IF NOT EXISTS research_indexed(run TEXT PRIMARY KEY, revision TEXT)")
        # Backfill on first use, keeping startup independent of library size.

    def preferences(self):
        if not self.available:
            return dict(depth='Standard', freshness=30, recall=0)
        with self.coordinator._database() as db:
            return dict(db.execute('SELECT depth,freshness,recall FROM research_preferences').fetchone())

    def configure(self, depth, freshness, recall):
        if depth not in ('Standard', 'Deep') or not 1 <= freshness <= 3650 or not 0 <= recall <= 30:
            raise ValueError('Invalid research settings.')
        with self.coordinator._database(write=True) as db:
            db.execute('UPDATE research_preferences SET depth=?,freshness=?,recall=?', (depth, freshness, recall))

    @staticmethod
    def _put(db, scope, niche, stage, kind, title, detail, *, run='', url='', opened=False,
             metrics=None, state='', stamp=None, project='', uid=None, subject=None):
        if kind not in KINDS or not all(isinstance(v, str) for v in (title, detail, niche)):
            raise ValueError('Unknown research observation.')
        title, detail = title.strip()[:240], detail.strip()[:16000]
        if not title or not detail or SENSITIVE_TEXT.search(title + detail + niche):
            raise ValueError('Enter a title and evidence without protected material.')
        if state and state not in STATES:
            raise ValueError('Unknown opportunity status.')
        if kind == 'Opportunity' and not state:
            state = 'Discovered'
        uid = uid or uuid4().hex
        subject = subject or sha256(json.dumps([scope, niche, kind, key(title)]).encode()).hexdigest()
        db.execute("""INSERT OR IGNORE INTO research_notes
            (id,run,scope,niche,stage,kind,title,detail,url,opened,metrics,state,stamp,subject,project)
            VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (uid, run, scope, niche, stage, kind, title, detail, safe_url(url), int(opened),
             json.dumps(clean_metrics(metrics or {})), state, stamp or now(), subject, project))
        return uid

    def save(self, scope, niche, kind, title, detail, **fields):
        if not self.available:
            raise ValueError('Research memory requires private controller storage.')
        if fields.get('url') and not safe_url(fields['url']):
            raise ValueError('Use a public HTTP or HTTPS source URL.')
        with self.coordinator._database(write=True) as db:
            return self._put(db, scope, niche, 'Owner', kind, title, detail, **fields)

    def share(self, uid, enabled):
        with self.coordinator._database(write=True) as db:
            db.execute('UPDATE research_notes SET shared=? WHERE id=?', (int(enabled), uid))

    def capture(self, run, scope, request, stage, answer, urls):
        if not self.available or request.get('creation_mode') == 'none':
            return
        attempt = len(request.get('rejected_attempts', []))
        stamp = now()
        with self.coordinator._database(write=True) as db:
            entries = answer.get('tests')
            for raw in entries[:100] if isinstance(entries, list) else []:
                item = observed(raw)
                try:
                    kind, title = item['kind'], item['title']
                    niche = request.get('niche') or item.get('niche', '')
                    url = safe_url(item.get('url'))
                    state = item.get('state', '') if kind == 'Opportunity' else ''
                    if state not in ('Discovered', 'Investigating', 'Promising', 'Waiting', 'Rejected'):
                        state = ''
                    uid = sha256(f'{run}/{attempt}/{stage}/{raw}'.encode()).hexdigest()
                    self._put(db, scope, niche, stage, kind, title, item['detail'], run=run,
                              url=url, opened=bool(url and url in urls), metrics=item.get('metrics'),
                              state=state, stamp=stamp, uid=uid)
                except (KeyError, TypeError, ValueError, OverflowError):
                    continue
            for url in urls:
                if safe_url(url):
                    self._put(db, scope, request.get('niche',''), stage, 'Source', urlsplit(url).hostname,
                              url, url=url, opened=True, run=run, stamp=stamp,
                              uid=sha256(f'{run}/{attempt}/{stage}/{url}'.encode()).hexdigest())

    def sync(self):
        """Index completed, rejected and historical reports without replaying any work."""
        if not self.available:
            return
        with self.coordinator._database() as db:
            rows = db.execute("""SELECT r.*,r.updated_at||r.status AS revision FROM portfolio_research r
                LEFT JOIN research_indexed i ON i.run=r.id WHERE r.status NOT IN ('queued','running')
                AND (i.revision IS NULL OR i.revision!=r.updated_at||r.status) ORDER BY r.rowid""").fetchall()
        for row in rows:
            req = observed(row['request'])
            with self.coordinator._database(write=True) as db:
                if req.get('creation_mode') != 'none' and not req.get('plan_upgrade'):
                    attempts = req.get('rejected_attempts') or []
                    for i, old in enumerate(attempts if isinstance(attempts,list) else []):
                        if isinstance(old, dict):
                            self._index(db, row, req, old, str(i), 'Rejected')
                    self._index(db, row, req, dict(row), 'final', row['status'])
                db.execute('INSERT OR REPLACE INTO research_indexed VALUES(?,?)', (row['id'], row['revision']))

    def _index(self, db, row, req, data, attempt, status):
        run, scope, stamp = row['id'], row['scope'], row['updated_at']
        niche = req.get('niche') or ''
        if not isinstance(niche,str) or SENSITIVE_TEXT.search(niche):
            return
        for stage, field, evidence in (('1a','draft','evidence_a'), ('1b','report','evidence_b')):
            report = data.get(field) or ''
            if not isinstance(report,str) or not report.strip() or SENSITIVE_TEXT.search(report):
                continue
            parsed = observed(report)
            body = parsed.get('report') or report
            if not isinstance(body, str) or not body.strip() or SENSITIVE_TEXT.search(body):
                continue
            urls = data.get(evidence) or []
            if isinstance(urls, str):
                try:
                    urls = json.loads(urls)
                except ValueError:
                    urls = []
            urls = [safe_url(u) for u in urls if safe_url(u)] if isinstance(urls,list) else []
            prefix = f'{run}:{attempt}:{stage}:'
            cited = cited_source_urls(report).intersection(urls)
            title = (str(req.get('instructions') or niche or '').strip() or 'Portfolio research').splitlines()[0][:180]
            if SENSITIVE_TEXT.search(title):
                title = 'Research report'
            self._put(db, scope, niche, stage, 'Report', title, body, run=run, stamp=stamp,
                      uid=prefix+'report', url=next(iter(sorted(cited)), ''), opened=bool(cited))
            if stage == '1b' and parsed.get('verdict') == 'NO_GO' and cited and not req.get('account_id'):
                self._put(db, scope, niche, stage, 'Risk', title, 'Rejected. ' + body, run=run,
                          stamp=stamp, uid=prefix+'rejection', url=sorted(cited)[0], opened=True)
            for url in urls:
                if not db.execute("SELECT 1 FROM research_notes WHERE run=? AND kind='Source' AND url=?",
                                  (run, url)).fetchone():
                    self._put(db, scope, niche, stage, 'Source', urlsplit(url).hostname, url, url=url,
                              opened=True, run=run, stamp=stamp, uid=prefix+url)
            if stage == '1b' and req.get('raw') and not req.get('plan_upgrade') and status == 'complete':
                from business_portfolio.tools.build_browser import parse_project
                try:
                    meta, _ = parse_project(report)
                    self._put(db, scope, niche, stage, 'Opportunity', meta['title'], body,
                              project=meta['id'], run=run, stamp=stamp, state='Converted',
                              uid=prefix+'project', url=next(iter(sorted(cited)), ''), opened=bool(cited))
                except (ValueError, TypeError, KeyError):
                    pass
            candidates = parsed.get('candidates') or parsed.get('opportunities') or []
            if not isinstance(candidates, list):
                continue
            created = iter(row['detail'].removeprefix('Local records: ').split(', '))
            for i, item in enumerate(candidates[:32]):
                if not isinstance(item, dict):
                    continue
                children = item.get('projects')
                plans = [item['project']] if 'project' in item else [item] + (children if isinstance(children,list) else [])
                for j, plan in enumerate(plans):
                    if not isinstance(plan, dict) or not isinstance(plan.get('title'), str):
                        continue
                    state = 'Investigating'
                    if stage == '1b' and cited:
                        if status == 'awaiting approval':
                            state = 'Verified'
                        elif status == 'complete' and row['detail'].startswith('Local records:'):
                            state = 'Converted'
                    if status in ('Rejected', 'rejected') or parsed.get('verdict') == 'NO_GO':
                        state = 'Rejected'
                    project = next(created,'').split(' ')[0] if state == 'Converted' else ''
                    metrics = {}
                    for note in db.execute("SELECT title,metrics FROM research_notes WHERE run=? AND kind='Opportunity' ORDER BY rowid", (run,)):
                        if key(note['title']) == key(plan['title']):
                            metrics.update(json.loads(note['metrics']))
                    try:
                        if 'cost_cad' in plan:
                            metrics['cost_cad'] = float(plan['cost_cad'])
                    except (ValueError, TypeError):
                        pass
                    try:
                        self._put(db, scope, item.get('niche') or niche, stage, 'Opportunity', plan['title'],
                                  plan.get('body') or plan.get('purpose') or body, run=run, stamp=stamp,
                                  state=state, project=project, metrics=metrics, uid=prefix+f'{i}-{j}-{status}',
                                  url=next(iter(sorted(cited)), ''), opened=bool(cited))
                    except (ValueError, TypeError):
                        continue

    def rows(self, *, scope=None, shared_only=False, sync=True):
        if sync:
            self.sync()
        if not self.available:
            return []
        with self.coordinator._database() as db:
            where, args = '', ()
            if shared_only:
                where = ' WHERE n.shared=1'
            elif scope is not None:
                where, args = ' WHERE n.shared=1 OR n.scope=?', (scope,)
            rows = db.execute("""SELECT n.*,r.status AS run_status FROM research_notes n
                LEFT JOIN portfolio_research r ON r.id=n.run""" + where +
                ' ORDER BY n.stamp DESC,n.rowid DESC', args).fetchall()
        items = [dict(r, metrics=json.loads(r['metrics'])) for r in rows]
        outcomes = {r['id']:r for r in self.results()} if any(r['stage']=='Outcome' for r in items) else {}
        for item in items:
            result = outcomes.get(item['id'])
            if result:
                # Only paired numbers may travel with a separately approved lesson.
                item['comparison'] = {k:dict(forecast=result['metrics'][k],actual=v,
                    delta=round(v-result['metrics'][k],5)) for k,v in result['actual'].items()
                    if k in result['metrics']}
        return items

    def compare(self, uid, actual, evidence, lesson, project=''):
        actual = clean_metrics(actual, actual=True)
        if (not actual or not evidence.strip() or not lesson.strip()
                or SENSITIVE_TEXT.search(evidence + lesson + project)):
            raise ValueError('Provide measured results, evidence and a lesson without credentials.')
        with self.coordinator._database(write=True) as db:
            row = db.execute("SELECT * FROM research_notes WHERE id=? AND kind='Opportunity'", (uid,)).fetchone()
            if not row:
                raise ValueError('Select the original opportunity forecast.')
            metrics = json.loads(row['metrics'])
            diff = {k: round(v-metrics[k], 5) for k,v in actual.items() if k in metrics}
            if not diff:
                raise ValueError('Measure at least one metric from this forecast.')
            if db.execute('SELECT 1 FROM research_results WHERE forecast=?', (uid,)).fetchone():
                raise ValueError('Already measured. Save a new forecast for the next period.')
            result = uuid4().hex
            db.execute('INSERT INTO research_results VALUES (?,?,?,?,?,?,?)',
                       (result,uid,now(),json.dumps(actual),evidence,lesson,project))
            self._put(db, row['scope'], row['niche'], 'Outcome', 'Lesson', row['title'],
                      lesson, project=project, uid=result)
        return diff

    def results(self):
        with self.coordinator._database() as db:
            rows = db.execute("""SELECT r.*, n.title,n.niche,n.scope,n.subject,n.metrics FROM research_results r
                JOIN research_notes n ON n.id=r.forecast ORDER BY r.rowid DESC""").fetchall()
        return [dict(r, actual=json.loads(r['actual']), metrics=json.loads(r['metrics'])) for r in rows]

    def measured(self, project, start):
        """Suggest logged values for a 30-day period. Missing observations stay missing."""
        end = (date.fromisoformat(start) + timedelta(days=30)).isoformat()
        with self.coordinator._database() as db:
            totals = db.execute("""SELECT kind, SUM(units)/1000000.0 AS value FROM private_ledger
                WHERE project_id=? AND date>=? AND date<? AND voided_at IS NULL AND (currency='CAD' OR kind='owner_minutes')
                GROUP BY kind""", (project,start,end)).fetchall()
            observations = db.execute("""SELECT p.platform,o.observed_on,o.metrics FROM channel_content c
                JOIN channel_publications p ON p.content_id=c.id JOIN channel_observations o ON o.publication_id=p.id
                WHERE c.project_id=? AND o.observed_on>=? AND o.observed_on<? ORDER BY o.observed_on DESC LIMIT 20""",
                (project,start,end)).fetchall()
        values = {r['kind']: r['value'] for r in totals}
        result = {}
        for dest, keys in [('revenue_cad', ('revenue','interest','dividend')), ('cost_cad', ('direct_cost','overhead','fee','refund'))]:
            if set(keys).intersection(values):
                result[dest] = round(sum(values.get(k,0) for k in keys), 6)
        if 'owner_minutes' in values:
            result['owner_hours'] = round(values['owner_minutes']/60, 4)
        return result, [dict(r) for r in observations]

    def opportunities(self, rows):
        latest, ratios = {}, defaultdict(dict)
        for result in self.results():
            predicted, actual = result['metrics'], result['actual']
            expected = predicted.get('revenue_cad',0)*predicted.get('success_pct',0)/100
            if 'revenue_cad' in actual and expected > 0:
                ratios[result['scope'],result['niche']].setdefault(result['subject'], actual['revenue_cad']/expected)
        for row in rows:
            if row['kind'] != 'Opportunity':
                continue
            item = latest.setdefault(row['subject'], dict(row, metrics=dict(row['metrics'])))
            if item['run'] and item['run'] == row['run']:
                item['metrics'] = {**row['metrics'], **item['metrics']}
        from .project_lifecycle import read_completions
        completed = {c['id'] for c in read_completions(self.coordinator.repo)}
        with self.coordinator._database() as db:
            if db.execute("SELECT 1 FROM sqlite_master WHERE name='income_account_history'").fetchone():
                completed.update(r[0] for r in db.execute("SELECT json_extract(payload,'$.id') FROM income_account_history WHERE kind='project_completed' AND json_valid(payload) AND json_extract(payload,'$.project_phase')='complete'"))
        for item in latest.values():
            if item['project'] in completed:
                item['state'] = 'Completed'
            sample = ratios[item['scope'],item['niche']]
            correction = 1
            if len(sample) >= 3:
                correction = (3 + len(sample)*min(2,median(sample.values())))/(3+len(sample))
            item['sample'] = len(sample)
            item['score'] = score(item['metrics'], correction)
        return sorted(latest.values(), key=lambda r: (r['state'] not in ('Completed','Converted','Rejected','Waiting'),
                      r['score'].get('cad_per_hour',-math.inf), r['score'].get('expected_profit',-math.inf),
                      r['score'].get('quality_pct',0)), reverse=True)

    def context(self, scope, query, niche, exclude=''):
        settings = self.preferences()
        if not settings['recall']:
            return []
        candidates = self.rows(scope=scope)
        # Disclosure of attachments and franchise evidence is specific to one run.
        with self.coordinator._database() as db:
            restricted = {r[0] for r in db.execute("""SELECT r.id FROM portfolio_research r
                WHERE r.scope=? AND (EXISTS (SELECT 1 FROM portfolio_chat_attachments a
                    WHERE a.owner='research' AND a.turn_id=r.id)
                    OR CASE WHEN json_valid(r.request) THEN
                        json_type(r.request,'$.reviewed_evidence') IS NOT NULL ELSE 1 END)""", (scope,))}
        rows = []
        for row in candidates:
            if row['kind']=='Source' or (exclude and row['run']==exclude):
                continue
            if not row['shared']:
                if row['stage'] in ('Owner','Outcome') or row['run'] in restricted:
                    continue
                if row['run_status'] in ('running','queued','interrupted','failed'):
                    continue
                if row['kind']=='Report' and not (
                        row['stage']=='1b' and scope.startswith('business_portfolio/niches/')
                        and row['run_status'] in ('complete','rejected') and row['opened']):
                    continue
            rows.append(row)
        from .research_tools import contextualize
        return contextualize(rows, query, niche, settings)

    def chat_rows(self):
        if not self.available:
            return []
        days = self.preferences()['freshness']
        return [dict(compact(r,days), kind='research', category=r['kind'], id=r['id'])
                for r in self.rows(shared_only=True)[:150]]

    def history(self):
        with self.coordinator._database() as db:
            return [dict(r) for r in db.execute('SELECT id,scope,stage,status,updated_at,detail FROM portfolio_research ORDER BY rowid DESC')]

    def run_text(self, ident):
        with self.coordinator._database() as db:
            row = db.execute('SELECT * FROM portfolio_research WHERE id=?', (ident,)).fetchone()
            specialists = db.execute('SELECT * FROM research_specialists WHERE run=? ORDER BY attempt,role', (ident,)).fetchall()
        request = observed(row['request'])
        parts = [row['status'], row['detail'], request.get('instructions','')]
        parts.extend(s['role'] + '\n' + s['report'] for s in specialists)
        parts.extend([row['draft'],row['report'],row['evidence_a'],row['evidence_b']])
        if request.get('rejected_attempts'):
            parts.append(json.dumps(request['rejected_attempts'], indent=2, ensure_ascii=False))
        return '\n\n'.join(str(p) for p in parts if p)

    def sources(self, rows):
        sources = {}
        # Later approval and conversion timestamps are not new page opens.
        evidence = {(r['run'],r['url']) for r in rows if r['kind']=='Source' and r['opened']}
        for row in rows:
            if not row['url']:
                continue
            entry = sources.setdefault(row['url'], dict(url=row['url'], opened='', runs=set(), passes=set(), mentions=0))
            entry['mentions'] += 1
            if row['kind'] not in ('Report','Source'):
                claims = entry.setdefault('claims', [])
                if len(claims) < 8:
                    claims.append(dict(date=row['stamp'][:10], title=row['title'], detail=row['detail'][:500],
                                       opened_in_pass=bool(row['opened'])))
            if row['opened'] and (row['kind']=='Source' or (row['run'],row['url']) not in evidence):
                entry['opened'] = max(entry['opened'],row['stamp'][:10])
                entry['runs'].add(row['run'])
                entry['passes'].add(row['stage'])
        days = self.preferences()['freshness']
        for entry in sources.values():
            entry['runs'] = len(entry['runs'])
            entry['passes'] = sorted(entry['passes'])
            entry['coverage'] = ('No observed visit' if not entry['opened'] else
                                 'Reopened in verification' if '1b' in entry['passes'] and len(entry['passes']) > 1
                                 else 'Visited in multiple runs' if entry['runs'] > 1 else 'Single run')
            entry['status'] = ('Unconfirmed' if not entry['opened'] else 'Recheck' if
                (date.today()-date.fromisoformat(entry['opened'])).days >= days else 'Opened')
        return sorted(sources.values(), key=lambda v: v['status'] == 'Opened')



def compact(row, days):
    age = (date.today()-date.fromisoformat(row['stamp'][:10])).days
    return dict(kind=row['kind'], title=row['title'], niche=row['niche'], state=row['state'],
                detail=row['detail'][:500], metrics=row['metrics'], date=row['stamp'][:10],
                source=row['url'], opened=bool(row['opened']), recheck=age>=days,
                **({'comparison':row['comparison']} if 'comparison' in row else {}))
