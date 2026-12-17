"""Only direct owner input may enter this handler. Never parse AI replies or inbox text."""
import re


def command(scheduler, account, message, limits):
    text = message.strip()
    if not account or not text:
        return None
    host = scheduler.host
    status = text.casefold().rstrip('?.') in {
        'status', 'status report', "what's happening", 'what are you working on',
        'how is it going', "how's it going", "what's going on"}
    match = re.fullmatch(r'(?:please )?(pause|stop|start|resume|prioritize|remove|queue) (?:the )?(task|project) (.+)', text, re.I)
    if not status and not match:
        return None
    with scheduler.dispatch_lock:
        tasks = [t for t in host.franchise_tasks.list_all() if t['account_id']==account]
        projects = scheduler.projects(account)
        queue = scheduler.project_queue(account)
        if status:
            settings = scheduler.manager(account)
            lines = ['Autonomous manager ' + ('on' if settings['enabled'] else 'off')]
            for ident, row in projects.items():
                selection = 'business_portfolio/' + row['path']
                state = queue.get(ident, {}).get('state','owner controlled')
                if any(w['state']=='running' for w in host.project_work.history(selection)):
                    state = 'running'
                elif (host.project_work.research_activity(selection) or {}).get('status') in ('running','queued'):
                    state = 'researching'
                lines.append(f"{ident} · {row['title']} · {state}")
            lines.extend(f"{t['title']} · {t['status']} · {t['mode']} · P{t['priority']}" for t in tasks)
            recent = scheduler.settings(account)[1].get('manager')
            if recent:
                lines.append('Latest review · ' + recent['detail'])
            return '\n'.join(lines)
        action, kind, target = (part.casefold() for part in match.groups())
        candidates = tasks if kind=='task' else projects.values()
        found = [r for r in candidates if target in (r['id'].casefold(), r['title'].casefold())]
        if len(found)!=1:
            raise ValueError('Use the exact title or ID of one active record in this franchise.')
        row, = found
        ident = row['id']
        if kind=='task':
            control = host.franchise_tasks.control
            if action in ('pause','stop'):
                control(ident,'Owner',row['priority'])
                host.task_runner.stop(account, ident)
                return 'Stop requested. Task returned to owner control.'
            if action in ('start','resume'):
                host.task_runner.start(account, independent=True, ident=ident)
                return 'Task worker requested.'
            if action=='queue' and row['status']!='queued':
                raise ValueError('Use Resume task to restart a blocked or interrupted task.')
            if action=='prioritize':
                control(ident,row['mode'],1)
                return 'Priority raised. Worker ownership unchanged.'
            control(ident, 'Removed' if action=='remove' else 'Manager',row['priority'])
        else:
            selection = 'business_portfolio/' + row['path']
            if action in ('pause','stop'):
                host.project_work.stop(selection)
                return 'Project stop requested.'
            if action=='remove':
                scheduler.dequeue(ident)
            elif action=='prioritize':
                with scheduler.coordinator._database(write=True) as db:
                    changed = db.execute("""UPDATE managed_projects SET priority=1
                        WHERE project=? AND account=? AND state='queued'""", (ident,account))
                    if not changed.rowcount:
                        raise ValueError('Queue this project before changing dispatch priority.')
            else:
                budget, days = limits()
                if action in ('start','resume'):
                    if any(w['state']=='running' for w in host.project_work.history(selection)):
                        raise ValueError('Worker already running.')
                    scheduler.dequeue(ident)
                    return host.project_work.start(selection,budget=budget,days=days)
                scheduler.queue_project(account,ident,2,budget,days)
        scheduler.wake.set()
        return 'Queue updated for ' + row['title']
