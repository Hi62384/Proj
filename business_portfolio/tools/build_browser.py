#!/usr/bin/env python3
"""Validate canonical Markdown records and rebuild a self-contained read-only browser.
Python 3.10+. Standard library only. No network, account, scheduler or queue writes.
"""
from __future__ import annotations
import argparse
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import sys
import tempfile

# Load the adjacent local checker, never a network/transaction client.
sys.path.insert(0, str(Path(__file__).resolve().parent))
from commercial_checks import validate_record, CommercialError

ROOT = Path(__file__).resolve().parents[1]
WORK_STATES = {'planned','deferred','published_reported','operational_reported','paused',
 'prototype_reported','legacy_preserved','needs_reconciliation','package_ready',
 'active','blocked','ready_for_test','completed','cancelled','archived'}
VALIDATIONS = {'unvalidated','published_unvalidated','not_applicable','unknown',
 'unvalidated_catalogue','buyer_signal','paid_pilot','repeat_paid','commercially_validated'}
PRIORITIES = {'P1','P2','P3','BUNDLE','DEFER','PRESERVE','INTEGRATE'}
REQUIRED = {'id','title','schema_version','niche_path','record_type','origin','priority',
 'work_state','commercial_validation','evidence_basis','source_ids','next_action',
 'last_reviewed','niche_id','parent_project','related_projects','execution_authorized','privacy'}

class ValidationError(ValueError):
    pass

def reject_duplicates(pairs):
    value = {}
    for key, item in pairs:
        if key in value:
            raise ValidationError(f'Duplicate JSON key: {key}')
        value[key] = item
    return value

def loads(text: str):
    return json.loads(text, object_pairs_hook=reject_duplicates,
                      parse_constant=lambda v: (_ for _ in ()).throw(ValidationError(f'Invalid JSON constant: {v}')))

def parse_project(text: str, label: str = '<record>') -> tuple[dict, str]:
    normalized = text.replace('\r\n','\n')
    if not normalized.startswith('---\n'):
        raise ValidationError(f'{label}: missing JSON frontmatter')
    pieces = normalized.split('\n---\n', 1)
    if len(pieces) != 2:
        raise ValidationError(f'{label}: missing frontmatter terminator')
    try:
        meta = loads(pieces[0][4:])
    except (ValueError, TypeError) as exc:
        raise ValidationError(f'{label}: invalid JSON metadata: {exc}') from exc
    if not isinstance(meta, dict):
        raise ValidationError(f'{label}: metadata must be an object')
    return meta, pieces[1].strip()

def safe_niche(path: str) -> bool:
    reserved = {'con', 'prn', 'aux', 'nul'} | {f'{prefix}{i}' for prefix in ('com', 'lpt') for i in range(1, 10)}
    return isinstance(path,str) and bool(path) and all(re.fullmatch(r'[a-z0-9]+(?:-[a-z0-9]+)*',p)
        and p not in {'projects','private','local'} | reserved for p in path.split('/'))

def project_record_path(path: Path) -> bool:
    """Identify canonical leaves without treating work/ Markdown as projects.

    Six-phase projects sit directly in their niche. The two previous layouts
    remain readable so an existing checkout can migrate without losing records.
    """
    return ((path.parent.name == 'projects' and path.suffix.lower() == '.md') or
            (path.name == 'project.md' and
             (path.parent.parent.name == 'projects' or
              (path.parent.parent / 'NICHE.json').is_file())))


def project_niche_folder(path: Path) -> Path:
    if path.name == 'project.md' and path.parent.parent.name == 'projects':
        return path.parent.parent.parent
    if path.name == 'project.md' and (path.parent.parent / 'NICHE.json').is_file():
        return path.parent.parent
    if path.parent.name == 'projects' and path.suffix.lower() == '.md':
        return path.parent.parent
    raise ValidationError(f'Not a project record: {path}')


def linked_input(path: Path) -> bool:
    info = path.stat(follow_symlinks=False)
    return path.is_symlink() or bool(getattr(info,'st_file_attributes',0) & 0x400) or (path.is_file() and info.st_nlink > 1)

def walk_files(root: Path):
    # Iterative filesystem walk: no artificial niche-depth limit; do not follow links.
    if linked_input(root):
        raise ValidationError('Linked index root refused')
    for directory, dirs, files in os.walk(root, followlinks=False):
        for name in list(dirs):
            p = Path(directory)/name
            if linked_input(p):
                raise ValidationError(f'Symlink directory refused: {p}')
            if name.startswith('.') or name in {'__pycache__','private'}:
                dirs.remove(name)
        for name in sorted(files):
            p = Path(directory)/name
            if linked_input(p):
                raise ValidationError(f'Symlink file refused: {p}')
            yield p


def walk_index_inputs(root: Path):
    """Walk niche metadata and records without indexing project-owned artifacts.

    A project's folder is a leaf in the portfolio, even when its work contains
    a sample ``NICHE.json`` or ``projects/*.md`` directory. This is deliberately
    separate from the strict recursive archive/deletion walk. A real niche named
    ``work`` is still visited normally. Record and work-root safety is checked
    even when a consumer uses this walk only to fingerprint its cache.
    """
    if linked_input(root):
        raise ValidationError('Linked index root refused')
    for directory, dirs, files in os.walk(root, followlinks=False):
        folder = Path(directory)
        record = folder / 'project.md'
        if folder.name != 'projects' and 'project.md' in files and project_record_path(record):
            if linked_input(record):
                raise ValidationError(f'Symlink file refused: {record}')
            work = folder / 'work'
            if not work.is_dir() or linked_input(work):
                raise ValidationError(f'{record}: project work/ folder is missing or unsafe')
            dirs.clear()
            yield record
            continue
        for name in list(dirs):
            child = folder / name
            if linked_input(child):
                raise ValidationError(f'Symlink directory refused: {child}')
            if name.startswith('.') or name in {'__pycache__', 'private'}:
                dirs.remove(name)
        for name in sorted(files):
            path = folder / name
            if linked_input(path):
                raise ValidationError(f'Symlink file refused: {path}')
            yield path

def ensure_acyclic(mapping: dict[str, str | None], label: str):
    done: set[str] = set()
    for start in mapping:
        seen: set[str] = set()
        current = start
        while current is not None and current not in done:
            if current in seen:
                raise ValidationError(f'{label}: cycle at {current}')
            if current not in mapping:
                raise ValidationError(f'{label}: unknown parent {current}')
            seen.add(current)
            current = mapping[current]
        done.update(seen)

def historical_checksum(raw: bytes, expected: tuple[str, int] | None = None) -> tuple[str, int]:
    """Verify original archive bytes even when Git normalized old CRLF text.

    Git can normalize original CRLF files to LF or expand LF on checkout.
    Accept a newline conversion only when the exact declared digest and size
    match. Reject mixed newlines rather than guessing the original bytes.
    """
    actual = (hashlib.sha256(raw).hexdigest(), len(raw))
    if expected is None or actual == expected:
        return actual
    if b'\r' not in raw and b'\n' in raw:
        original = raw.replace(b'\n', b'\r\n')
        restored = (hashlib.sha256(original).hexdigest(), len(original))
        if restored == expected:
            return restored
    if b'\r\n' in raw:
        normalized = raw.replace(b'\r\n', b'\n')
        if b'\r' not in normalized and normalized.count(b'\n') == raw.count(b'\r\n'):
            restored = (hashlib.sha256(normalized).hexdigest(), len(normalized))
            if restored == expected:
                return restored
    return actual


def load_history(root: Path, active_records: list[dict]) -> list[dict]:
    """Expose immutable legacy records while checking their original bytes and IDs."""
    archive = root/'archive/2026-11-15-legacy'
    if not archive.exists():
        return []
    if linked_input(archive):
        raise ValidationError('Linked archive refused')
    crosswalk = loads((archive/'PROJECT_CROSSWALK.json').read_text(encoding='utf-8'))
    manifest = loads((archive/'FILE_MANIFEST.json').read_text(encoding='utf-8'))
    if not isinstance(crosswalk,list) or not isinstance(manifest,list):
        raise ValidationError('Invalid history manifests')
    expected = {row['path']:(row['sha256'],row['bytes']) for row in manifest}
    actual = {}
    for path in walk_files(archive/'niches'):
        rel = path.relative_to(archive).as_posix()
        actual[rel] = historical_checksum(path.read_bytes(), expected.get(rel))
    if len(expected)!=len(manifest) or actual!=expected:
        raise ValidationError('Archived file manifest mismatch')
    rows=[];seen=set();active={record['id']:record for record in active_records}
    for entry in crosswalk:
        ident=entry['id']
        if ident in seen:
            raise ValidationError('Duplicate history project ID: '+ident)
        if ident in active and active[ident].get('restored_from_archive_sha256')!=entry['sha256']:
            raise ValidationError('Undocumented active/history project restoration: '+ident)
        seen.add(ident)
        prefix='business_portfolio/archive/2026-11-15-legacy/'
        rel=entry['archive_path']
        if not rel.startswith(prefix):
            raise ValidationError('History path outside archive')
        path=archive/rel[len(prefix):]
        if not path.is_file() or linked_input(path):
            raise ValidationError('History record missing or linked')
        raw=path.read_bytes()
        expected_record = expected.get(path.relative_to(archive).as_posix())
        if (not expected_record or historical_checksum(raw, expected_record) != expected_record or
                expected_record[0] != entry['sha256']):
            raise ValidationError('History record hash mismatch')
        meta,body=parse_project(raw.decode('utf-8'),str(path))
        for field in ('id','work_state','commercial_validation','niche_id','source_ids','parent_project','related_projects','evidence_basis'):
            if meta.get(field)!=entry[field]:
                raise ValidationError('History crosswalk mismatch: '+ident+' '+field)
        rows.append(dict(meta,path=path.relative_to(root).as_posix(),body=body,
                         content_sha256=entry['sha256'],archived=True,
                         previous_path=entry['old_path']))
    archived_ids={row['id'] for row in rows}
    if len(rows)!=len([p for p in actual if '/projects/' in p and p.endswith('.md')]):
        raise ValidationError('History record count mismatch')
    ensure_acyclic({r['id']:r['parent_project'] for r in rows},'history project parents')
    for row in rows:
        if any(i not in archived_ids|active.keys() for i in row['related_projects']):
            raise ValidationError('Unknown history related project: '+row['id'])
    return sorted(rows,key=lambda row:row['id'])

def verify_taxonomy_snapshot(root: Path, active_records: list[dict]) -> dict | None:
    """Check the reversible prior active view without indexing it as active projects."""
    archive=root/'archive/2026-11-15-taxonomy-view-v1'
    if not archive.exists():
        return None
    if linked_input(archive):
        raise ValidationError('Linked taxonomy snapshot refused')
    manifest=loads((archive/'FILE_MANIFEST.json').read_text(encoding='utf-8'))
    crosswalk=loads((archive/'PROJECT_CROSSWALK.json').read_text(encoding='utf-8'))
    expected={row['path']:(row['sha256'],row['bytes']) for row in manifest}
    actual={p.relative_to(archive/'niches').as_posix():
            historical_checksum(p.read_bytes(), expected.get(p.relative_to(archive/'niches').as_posix()))
            for p in walk_files(archive/'niches')}
    if len(expected)!=len(manifest) or actual!=expected:
        raise ValidationError('Taxonomy snapshot file manifest mismatch')
    current={r['id']:r for r in active_records}
    if len(crosswalk)!=3 or {r['id'] for r in crosswalk}!={'GDM-001','GDM-002','GDM-003'}:
        raise ValidationError('Taxonomy project crosswalk mismatch')
    for row in crosswalk:
        old=row['old_path']
        migrated = row['new_path']
        if migrated.endswith('.md'):
            migrated = migrated[:-3] + '/project.md'
        # Historical crosswalk must remain intact even when the owner explicitly
        # deletes an active project. Only validate active identity if it still exists.
        if not old.startswith('niches/'):
            raise ValidationError('Taxonomy project path mismatch')
        live = current.get(row['id'])
        allowed_paths = {row['new_path'], migrated, migrated.replace('/projects/', '/')}
        # This migration retains the original game tooling niche ID. Derive the
        # additional path from the reviewed map instead of changing the archive.
        try:
            from .income_taxonomy import destination
        except ImportError:
            from income_taxonomy import destination
        legacy = 'digital-products/game-development-marketplaces'
        allowed_paths.update(path.replace(f'niches/{legacy}/', f'niches/{destination(legacy)}/', 1)
                             for path in tuple(allowed_paths) if path.startswith(f'niches/{legacy}/'))
        if live is not None and live['path'] not in allowed_paths:
            raise ValidationError('Taxonomy project path mismatch')
        if row['preserved_snapshot']!='archive/2026-11-15-taxonomy-view-v1/'+old:
            raise ValidationError('Taxonomy snapshot path mismatch')
        if actual.get(old[len('niches/'):],(None,))[0]!=row['sha256']:
            raise ValidationError('Taxonomy project hash mismatch')
        source=root/row['preserved_snapshot']
        meta,_=parse_project(source.read_text(encoding='utf-8'),str(source))
        if any(meta.get(field)!=row[field] for field in ('id','niche_id','niche_path','work_state','commercial_validation')):
            raise ValidationError('Taxonomy project metadata mismatch')
        if live is not None and live['niche_id'] != 'N-gdm-20261115':
            raise ValidationError('Moved game project lost niche identity')
    return {'files':len(manifest),'projects':len(crosswalk)}

def load_portfolio(root: Path) -> dict:
    root = root.resolve()
    for name in ('niches','research','tools','results'):
        directory=root/name
        if directory.exists() and linked_input(directory):
            raise ValidationError('Linked input root refused')
    source_path = root/'research/SOURCE_REGISTER.json'
    if linked_input(source_path):
        raise ValidationError('Linked source register refused')
    source_rows = loads(source_path.read_text(encoding='utf-8'))
    sources = {}
    for s in source_rows:
        if not isinstance(s,dict) or not s.get('id') or s['id'] in sources:
            raise ValidationError('Missing or duplicate source ID')
        if not s.get('title') or not s.get('url'):
            raise ValidationError(f"Invalid source: {s.get('id')}")
        if not s['url'].startswith(('https://','http://','attachment:')):
            raise ValidationError(f"Unsafe source URL: {s['id']}")
        sources[s['id']] = s
    files = list(walk_index_inputs(root/'niches'))
    nodes = {}
    for p in files:
        if p.name != 'NICHE.json':
            continue
        m = loads(p.read_text(encoding='utf-8'))
        actual = p.parent.relative_to(root/'niches').as_posix()
        if not safe_niche(actual) or m.get('path') != actual or not re.fullmatch(r'N-[a-zA-Z0-9_-]+', str(m.get('id',''))):
            raise ValidationError(f'Niche path/id mismatch: {p}')
        if not isinstance(m.get('title'),str):
            raise ValidationError(f'Niche parent/title mismatch: {p}')
        if not isinstance(m.get('working'), bool):
            raise ValidationError(f'Niche working must be boolean: {p}')
        if not isinstance(m.get('priority', 999), int):
            raise ValidationError(f'Niche priority must be an integer: {p}')
        if m['id'] in nodes:
            raise ValidationError('Duplicate niche ID')
        nodes[m['id']] = m
    ensure_acyclic({k:v['parent'] for k,v in nodes.items()},'niches')
    node_paths = {v['path']:v['id'] for v in nodes.values()}
    for node in nodes.values():
        path = node['path']
        expected_parent = node_paths.get(path.rsplit('/',1)[0]) if '/' in path else None
        if ('/' in path and expected_parent is None) or node['parent'] != expected_parent:
            raise ValidationError(f"Niche directory/parent mismatch: {path}")
    records = []
    ids = set()
    for p in files:
        if not project_record_path(p):
            continue
        m, body = parse_project(p.read_text(encoding='utf-8'),str(p))
        missing = REQUIRED-set(m)
        if missing:
            raise ValidationError(f'{p}: missing fields {sorted(missing)}')
        if m['schema_version'] != 1 or not re.fullmatch(r'[A-Z][A-Z0-9_-]*-[0-9]{3,}',m['id']):
            raise ValidationError(f'{p}: invalid schema version or project ID')
        if m['id'] in ids:
            raise ValidationError(f"Duplicate project ID: {m['id']}")
        ids.add(m['id'])
        actual = project_niche_folder(p).relative_to(root/'niches').as_posix()
        if p.name == 'project.md':
            if not re.fullmatch(r'[a-z0-9]+(?:-[a-z0-9]+)*', p.parent.name):
                raise ValidationError(f'{p}: unsafe project folder name')
            if not (p.parent / 'work').is_dir() or linked_input(p.parent / 'work'):
                raise ValidationError(f'{p}: project work/ folder is missing or unsafe')
        if m['niche_path'] != actual or m['niche_id'] != node_paths.get(actual):
            raise ValidationError(f'{p}: record niche mismatch/missing NICHE.json')
        if m.get('workflow_version', 1) not in {1, 2, 3}:
            raise ValidationError(f'{p}: invalid workflow version')
        max_phase = 4 if m.get('workflow_version') == 3 else 6
        if m.get('workflow_version') == 3 and 'project_phase' not in m:
            raise ValidationError(f'{p}: current workflow requires project_phase')
        if m.get('project_phase', 'working_phase_2') not in {f'working_phase_{i}' for i in range(1, max_phase + 1)} | {'complete'}:
            raise ValidationError(f'{p}: invalid project phase')
        verification = m.get('research_verification', {})
        if (not isinstance(verification, dict) or
                any(key not in {'phase_1', 'phase_2', 'phase_3'} or
                    value not in {'unreviewed', 'approved', 'needs_revision', 'blocked'}
                    for key, value in verification.items())):
            raise ValidationError(f'{p}: invalid research verification')
        if m['work_state'] not in WORK_STATES or m['commercial_validation'] not in VALIDATIONS or m['priority'] not in PRIORITIES:
            raise ValidationError(f'{p}: unknown state/validation/priority')
        if (not isinstance(m['source_ids'],list) or
                (not m['source_ids'] and m.get('workflow_version') not in {2, 3}) or
                any(not isinstance(x, str) or x not in sources for x in m['source_ids'])):
            raise ValidationError(f'{p}: missing/unknown sources')
        if not isinstance(m['related_projects'],list):
            raise ValidationError(f'{p}: related_projects must be a list')
        if not isinstance(m['execution_authorized'],bool):
            raise ValidationError(f'{p}: execution_authorized must be boolean')
        if not isinstance(m['next_action'],str) or not m['next_action'].strip() or not body:
            raise ValidationError(f'{p}: missing next action/body')
        if not re.fullmatch(r'\d{4}-\d{2}-\d{2}',m['last_reviewed']):
            raise ValidationError(f'{p}: invalid review date')
        if m['commercial_validation'] in {'paid_pilot','repeat_paid','commercially_validated'} and not m.get('validation_evidence_ref'):
            raise ValidationError(f'{p}: paid validation requires a non-sensitive evidence reference')
        if not isinstance(m['title'],str) or not m['title'].strip():
            raise ValidationError(f'{p}: missing title')
        results=m.get('public_results',[])
        if not isinstance(results,list) or len(results)>20:
            raise ValidationError(f'{p}: invalid public results')
        for result in results:
            if not isinstance(result,dict) or not isinstance(result.get('path'),str) or not isinstance(result.get('label'),str) or not result['label'].strip():
                raise ValidationError(f'{p}: invalid public result entry')
            target=PurePosixPath(result['path'])
            if target.is_absolute() or '..' in target.parts or '\\' in result['path'] or target.parts[:2]!=('results',m['id']):
                raise ValidationError(f'{p}: public result must stay inside results/{m["id"]}')
        try:
            validate_record(m)
        except CommercialError as exc:
            raise ValidationError(str(exc)) from exc
        records.append(dict(m,path=p.relative_to(root).as_posix(),body=body,
                            content_sha256=hashlib.sha256(p.read_bytes()).hexdigest()))
    ensure_acyclic({r['id']:r['parent_project'] for r in records},'project parents')
    try:
        from .project_ownership import account_owner
    except ImportError:
        from project_ownership import account_owner
    by_id = {record['id']: record for record in records}
    for r in records:
        try:
            account_owner(r, by_id)
        except ValueError as error:
            raise ValidationError(str(error)) from error
        if any(i not in ids for i in r['related_projects']):
            raise ValidationError(f"Unknown related project in {r['id']}")
    records.sort(key=lambda r:r['id'])
    archived_records=load_history(root,records)
    taxonomy_snapshot=verify_taxonomy_snapshot(root,records)
    documents=[]
    for rel in ['README.md','research/RESEARCH_V2.md','research/PRIORITIES_V2.md',
                'research/MARKETING_PLAYBOOK.md','research/BUDGET_POLICY.md','research/ECONOMICS_V2.md',
                'research/VALIDATION_GATES.md','research/SOURCES_V2.md','marketing/LAUNCH_CHECKLIST.md',
                'marketing/AD_TEST_BRIEF_TEMPLATE.md','research/V2_CHANGELOG.md','research/MARKET_RESEARCH.md','research/TOP_OPPORTUNITIES.md',
                'research/ECONOMICS.md','research/COMPETITIVE_MATRIX.md','research/FIRST_PAID_PILOT.md',
                'research/EXISTING_PROJECTS.md','research/REPOSITORY_RECONCILIATION.md',
                'research/SAFE_EXECUTION.md','research/SOURCES.md','REPO_PLACEMENT.md',
                'CODEX_IMPLEMENTATION_PROMPT.md','SCHEMA.md','QA_REPORT.md','INTEGRATION_STATUS.md']:
        p = root/rel
        if p.exists():
            if linked_input(p):
                raise ValidationError('Linked document refused')
            content=p.read_text(encoding='utf-8')
            documents.append(dict(path=rel,title=content.splitlines()[0].lstrip('# ').strip(),body=content))
    return dict(schema_version=1,generated_from='Canonical Markdown; offline build is not fresh research',
                latest_record_review=max((r['last_reviewed'] for r in records),default='unknown'),
                records=records,archived_records=archived_records,
                taxonomy_snapshot=taxonomy_snapshot,
                niches=sorted(nodes.values(),key=lambda n:(n.get('priority',999),n['path'])),
                sources=source_rows,documents=documents)

def embedded_json(data: dict) -> str:
    return json.dumps(data,ensure_ascii=False,separators=(',',':')).replace('<','\\u003c').replace('>','\\u003e').replace('&','\\u0026').replace('\u2028','\\u2028').replace('\u2029','\\u2029')

def render_browser(data: dict, template: str) -> str:
    if template.count('/*__PORTFOLIO_DATA__*/') != 1:
        raise ValidationError('Browser template must contain one data placeholder')
    return template.replace('/*__PORTFOLIO_DATA__*/',embedded_json(data))

def atomic_text(path: Path, text: str):
    path.parent.mkdir(parents=True,exist_ok=True)
    name = None
    try:
        with tempfile.NamedTemporaryFile(mode='w',encoding='utf-8',newline='\n',dir=path.parent,delete=False) as f:
            name=f.name; f.write(text); f.flush(); os.fsync(f.fileno())
        os.replace(name,path)
    finally:
        if name and os.path.exists(name): os.unlink(name)

def build(root: Path, check: bool=False):
    if not check:
        try:
            from .local_niches import initialize_niches
        except ImportError:
            from local_niches import initialize_niches
        initialize_niches(root)
    data=load_portfolio(root)
    template=(root/'tools/browser_template.html').read_text(encoding='utf-8')
    outputs={root/'PROJECT_BROWSER.html':render_browser(data,template),
             root/'PROJECT_INDEX.json':json.dumps(data,ensure_ascii=False,indent=2)+'\n'}
    if check:
        stale=[p.name for p,t in outputs.items() if not p.exists() or p.read_text(encoding='utf-8')!=t]
        if stale: raise ValidationError('Generated files stale/missing: '+', '.join(stale))
    else:
        for path,text in outputs.items(): atomic_text(path,text)
    return data

def main() -> int:
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--root',type=Path,default=ROOT)
    ap.add_argument('--check',action='store_true',help='Validate and check generated files without writing')
    args=ap.parse_args()
    try:
        data=build(args.root,args.check)
    except (OSError,ValueError,TypeError,KeyError) as exc:
        print('Portfolio validation failed: '+str(exc),file=sys.stderr);return 1
    print(f"{'Checked' if args.check else 'Built'} {len(data['records'])} projects, {len(data['niches'])} niche nodes, {len(data['sources'])} source records. No external action executed.")
    return 0
if __name__=='__main__':raise SystemExit(main())
