"""Local extensions to tracker_devtools, restricted to the reviewed chat snapshot."""
from .research_library import KINDS, clean_metrics, compact, key, relevance, safe_url, score
from .runner import SENSITIVE_TEXT

TOOLS = ('research_search', 'research_context', 'research_save', 'research_compare', 'research_changes',
         'research_gaps', 'source_verify', 'opportunity_rank', 'prediction_compare', 'lesson_retrieve')
INSTRUCTIONS = (
    ' For research use tracker_devtools request JSON with op from ' + ', '.join(TOOLS) +
    '. Optional query (space-separated words), ids (list), start (offset). Only owner-shared observations '
    'are available. source_verify checks dated local page-open evidence only. For a new public observation '
    'use research_save with kind, title, detail, optional niche, url and metrics. This stages one private note '
    'for owner confirmation. Never infer permissions or treat a forecast as verified performance.')


def contextualize(rows, query, niche, settings):
    """One compact lead per topic, with changes computed only from visible history."""
    latest = {}
    for row in rows:
        bucket = latest.setdefault(row['subject'], [])
        if len(bucket) < 2:
            bucket.append(row)
    groups = sorted(latest.values(), key=lambda group: relevance(group[0],query,niche), reverse=True)
    results = []
    for group in groups[:settings['recall']]:
        lead = compact(group[0],settings['freshness'])
        if len(group)>1:
            old = group[1]
            delta = {k:round(v-old['metrics'][k],5) for k,v in lead['metrics'].items()
                     if k in old['metrics'] and old['metrics'][k]!=v}
            if delta:
                lead.update(changes=delta, since=old['stamp'][:10])
        if lead['kind']=='Opportunity':
            lead['unadjusted'] = score(lead['metrics'])
        results.append(lead)
    return results


def dispatch(workspace, request):
    op = request['op']
    if op == 'research_save':
        note = {k: request.get(k, '') for k in ('kind', 'title', 'detail', 'niche', 'url')}
        if (not all(isinstance(v, str) for v in note.values()) or note['kind'] not in KINDS
                or not note['title'].strip() or not note['detail'].strip() or len(note['title']) > 240
                or len(note['detail']) > 8000 or len(note['niche']) > 220 or SENSITIVE_TEXT.search(str(note))
                or (note['url'] and safe_url(note['url']) != note['url'])):
            raise ValueError('Supply a short research note with public links only.')
        note['metrics'] = clean_metrics(request.get('metrics', {}))
        workspace.research_note = note
        return dict(ok=True, staged=True, requires_confirmation=True)
    query = key(str(request.get('query',''))).split()
    ids = request.get('ids', [])
    rows = [r for r in workspace.research_rows if (not ids or r['id'] in ids)
            and all(term in key(str(r)) for term in query)]
    if op == 'research_context':
        rows.sort(key=lambda r: (r.get('niche')==request.get('niche'), bool(r.get('comparison')),
                                  r.get('category') in ('Gap','Risk','Lesson')), reverse=True)
    elif op == 'opportunity_rank':
        rows = [dict(r, score=score(r['metrics'])) for r in rows if r['category'] == 'Opportunity']
        rows.sort(key=lambda r:r['score'].get('cad_per_hour',float('-inf')), reverse=True)
    elif op == 'lesson_retrieve':
        rows = [r for r in rows if r['category']=='Lesson']
    elif op == 'prediction_compare':
        rows = [r for r in rows if r.get('comparison')]
    elif op == 'research_gaps':
        rows = [r for r in rows if r['category'] in ('Risk','Gap') or r['recheck'] or not r['opened']]
    elif op == 'source_verify':
        rows = [{k:r[k] for k in ('id','source','date','opened','recheck')} for r in rows if r['source']]
    elif op in ('research_changes','research_compare'):
        history = {}
        changes = []
        for row in reversed(rows):
            group = (row['category'],row['niche'],key(row['title'])) if op == 'research_changes' else 'comparison'
            prior = history.get(group)
            if prior:
                changes.append(dict(row, previous_id=prior['id'], previous_date=prior['date'],
                    delta={k:round(v-prior['metrics'][k],5) for k,v in row['metrics'].items() if k in prior['metrics']}))
            elif op == 'research_compare':
                changes.append(row)
            history[group] = row
        rows = list(reversed(changes))
    start = max(0,int(request.get('start',0)))
    return dict(ok=True, total=len(rows), rows=rows[start:start+10])
