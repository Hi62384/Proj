"""Persistent AI activity is distinct from verified project progress."""
from time import time

PRIORITY = {'failed': 1, 'queued': 2, 'running': 3, 'approval': 4, 'proposal': 5}
LABELS = {'failed': 'Blocked, failed or interrupted', 'queued': 'Queued for AI resources',
          'running': 'AI work in progress', 'approval': 'Waiting for owner action',
          'proposal': 'Verified proposal ready to review'}

def combine(first, second):
    if first is None:
        return second
    if second is None:
        return first
    return second if PRIORITY[second] > PRIORITY[first] else first

def activity_snapshot(host):
    """Return selections or stable project IDs with currently relevant states.

    One batched, read-only DB snapshot; no model calls and no file crawling.
    """
    result = {}
    def put(scope, state):
        if scope and state:
            result[scope] = combine(result.get(scope), state)
    states = {'queued':'queued', 'running':'running', 'awaiting approval':'proposal',
              'failed':'failed', 'interrupted':'failed', 'blocked':'failed', 'needs review':'failed'}
    with host.coordinator._database() as db:
        for row in db.execute("""SELECT scope,status,stage FROM portfolio_research r
                WHERE r.rowid=(SELECT MAX(p.rowid) FROM portfolio_research p WHERE p.scope=r.scope)"""):
            put(row['scope'], states.get(row['status']))
        for row in db.execute("""SELECT c.selection,t.status FROM scope_conversations c JOIN scope_turns t
                  ON t.conversation_id=c.id
                  WHERE t.rowid=(SELECT MAX(s.rowid) FROM scope_turns s WHERE s.conversation_id=c.id)"""):
            put(row['selection'], states.get(row['status']))
        for row in db.execute("""SELECT o.project_id,w.state,w.last_error,l.token
                FROM worker_work_options o JOIN workers w ON w.id=o.worker_id
                LEFT JOIN leases l ON l.worker_id=w.id AND l.expires_at>?
                WHERE o.rowid=(SELECT MAX(p.rowid) FROM worker_work_options p WHERE p.project_id=o.project_id)""", (time(),)):
            if row['state']=='running':
                put('project:'+row['project_id'], 'running' if row['token'] else 'queued')
            elif row['last_error']:
                put('project:'+row['project_id'], 'failed')
        for row in db.execute("""SELECT DISTINCT project_id FROM requests
                WHERE status='pending' AND expires_at>?""", (time(),)):
            put('project:'+row['project_id'], 'approval')
        for row in db.execute("""SELECT id,account_id,status,phase,detail FROM franchise_tasks WHERE status!='absorbed'"""):
            put('franchise-task:'+row['id'], 'queued' if row['status'] == 'running' and 'Waiting' in row['detail'] else states.get(row['status']))
        for row in db.execute("SELECT account_id,status,current_task FROM franchise_task_queue"):
            if row['status']=='running':
                put(row['account_id'].replace('-',':',1), 'running' if row['current_task'] else 'queued')
    return result
