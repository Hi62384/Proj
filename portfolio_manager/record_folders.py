"""Record-owned folder resolution and human-readable project presentations."""
from pathlib import Path
import html
import json
import re

from business_portfolio.tools.income_models import display_phase
from .project_lifecycle import project_phase
from .workspace import account_selection_id, account_completion_selection, context_path


def record_folder(host, selection):
    from .private_projects import private_project_id
    from .runner import _ensure_private_dir
    account = account_selection_id(selection)
    private = private_project_id(selection)
    completed = account_completion_selection(selection)
    if completed:
        from .runner import _ordinary_directory
        owner, ident = completed
        if not host.income_accounts.completion_record(owner, ident):
            raise ValueError('The retained completion is unavailable.')
        root = host.repo / 'business_portfolio' / '.local' / 'account_completions' / ident / 'original'
        if all(_ordinary_directory(p) for p in (root, root.parent, root.parent.parent, root.parent.parent.parent)):
            return root
        raise ValueError('No retained work folder is available for this completed project.')
    if account:
        if not host.income_accounts.get(account):
            raise ValueError('The franchise is unavailable.')
        root = host.coordinator.db_path.parent
        return _ensure_private_dir(root / 'franchises' / account, root)
    if private:
        return host.private_projects.work_folder(private)
    path = context_path(host.repo, selection)
    if path.suffix == '.json' and path.parent.name == 'completed_projects':
        receipt = json.loads(path.read_text(encoding='utf-8'))
        for key in ('artifact_directory', 'recovery_project', 'source_project'):
            value = receipt.get(key)
            if not isinstance(value, str) or not value:
                continue
            for candidate in (host.repo / value, host.repo / 'business_portfolio' / value):
                try:
                    folder = context_path(host.repo, candidate)
                    folder = folder if folder.is_dir() else folder.parent
                    if folder.is_dir():
                        return folder
                except (OSError, ValueError):
                    # Completed artifacts may be intentionally retained in the
                    # ignored .local tree, which the general explorer excludes.
                    from .runner import _ensure_private_dir
                    root = (host.repo / 'business_portfolio' / '.local').resolve()
                    try:
                        if '..' in candidate.parts or not candidate.is_relative_to(root) or not candidate.exists():
                            continue
                        folder = candidate if candidate.is_dir() else candidate.parent
                        if folder.resolve().is_relative_to(root):
                            return _ensure_private_dir(folder, root)
                    except (OSError, ValueError):
                        continue
        raise ValueError('No retained work folder is available for this completed project.')
    if path.is_file():
        return path.parent
    if path.is_dir():
        return path
    raise ValueError('The selected record folder is unavailable.')


def project_panels(meta, body, archived=False):
    from .workspace_window import overall_project_progress
    escape = lambda value: html.escape(str(value))
    def field(label, value):
        return '<p><b>' + escape(label) + '</b> · ' + escape(value if value is not None and value != '' else 'Not recorded') + '</p>'
    def values(key):
        value = meta.get(key, [])
        return ', '.join(str(v) for v in value) if isinstance(value, list) else str(value or '')
    brief = re.search(r'(?ms)^## (?:Project brief|Project overview|Description|Project description)\s*\n(.*?)(?=^## |\Z)', body)
    purpose = re.search(r'(?m)^\*\*Purpose:\*\*\s*(.+)$', body)
    description = meta.get('description') or (brief.group(1).strip() if brief else purpose.group(1) if purpose else '')
    static = ['<h2>' + escape(meta['title']) + '</h2>',
              field('Project ID', meta.get('id')), field('Niche', meta.get('niche_path', '').replace('-', ' ')),
              field('Tags', values('platform_tags') or values('tags')),
              field('Proposed release platforms', values('platforms_proposed')),
              field('Verified platforms', values('platforms_supported')),
              '<h3>Description</h3><p>' + escape(description or 'No description recorded.').replace('\n', '<br>') + '</p>']
    phase = project_phase(meta)
    percent, measured = overall_project_progress(meta, body)
    progress = ['<h2>' + str(percent) + '%</h2>',
                '<p>' + ('Estimated overall progress' if measured else 'Phase baseline; detailed progress is not measured') + '</p>',
                field('Phase', display_phase(meta, phase)),
                field('Work status', str(meta.get('work_state', '')).replace('_', ' ')),
                field('Current task / next step', meta.get('next_action')),
                field('Deadline', meta.get('due_date')),
                field('Priority', meta.get('priority')),
                field('Commercial evidence', str(meta.get('commercial_validation', '')).replace('_', ' ')),
                '<h3>Tasks</h3>']
    done = re.findall(r'(?m)^\s*- \[[xX]\] (.+)$', body)
    todo = re.findall(r'(?m)^\s*- \[ \] (.+)$', body)
    progress.append(field('Completed', len(done)))
    for tasks, label in ((todo, 'Remaining'), (done, 'Completed')):
        if tasks:
            progress.append('<h4>' + label + '</h4><ul>' + ''.join('<li>' + escape(task) + '</li>' for task in tasks) + '</ul>')
    progress.append('<h3>Important links</h3>')
    links = []
    for key in ('sale_links', 'marketing_links', 'other_links', 'release_urls', 'public_results'):
        value = meta.get(key, [])
        if isinstance(value, list):
            for entry in value:
                url = entry.get('path') if isinstance(entry, dict) else entry
                if isinstance(url, str) and url.startswith(('https://', 'http://')) and url not in links:
                    links.append(url)
    progress.extend('<p><a href="' + html.escape(url, quote=True) + '">' + escape(url) + '</a></p>' for url in links)
    if not links:
        progress.append('<p>No links recorded.</p>')
    return ''.join(static), ''.join(progress)
