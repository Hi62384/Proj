"""Record-owned folder resolution and human-readable project presentations."""
import json

from .workspace import account_selection_id, completed_account_selection, context_path


def record_folder(host, selection):
    from .private_projects import private_project_id
    from .runner import _ensure_private_dir
    account = account_selection_id(selection)
    private = private_project_id(selection)
    from .franchise_tasks import selection_id
    task = selection_id(selection)
    if task:
        record = host.franchise_tasks.by_id(task)
        if not record:
            raise ValueError('The franchise task is unavailable.')
        return host.franchise_tasks.folder(record['account_id'], task)
    if account:
        if not host.income_accounts.get(account):
            raise ValueError('The franchise is unavailable.')
        root = host.coordinator.db_path.parent
        return _ensure_private_dir(root / 'franchises' / account, root)
    if private:
        return host.private_projects.work_folder(private)
    completion = completed_account_selection(selection)
    if completion:
        retained = host.income_accounts.get_completion(*completion)
        if not retained:
            raise ValueError('The retained franchise completion is unavailable.')
        from business_portfolio.tools.build_browser import parse_project
        try:
            meta, _ = parse_project(retained.get('completed_record', ''))
        except (ValueError, TypeError):
            meta = {}
        if meta.get('verified_adaptive_results'):
            from .adaptive_execution import artifact_root
            return artifact_root(host.coordinator, completion[1])
        root = (host.repo / 'business_portfolio' / '.local').resolve()
        folder = root / 'account_completions' / completion[1] / 'original' / 'work'
        if not folder.is_dir() or not folder.resolve().is_relative_to(root):
            raise ValueError('No retained work folder is available for this completed project.')
        return _ensure_private_dir(folder, root)
    path = context_path(host.repo, selection)
    if path.suffix == '.json' and path.parent.name == 'completed_projects':
        receipt = json.loads(path.read_text(encoding='utf-8'))
        from business_portfolio.tools.build_browser import parse_project
        try:
            meta, _ = parse_project(receipt.get('completed_record',''))
        except (ValueError, TypeError):
            meta = {}
        if meta.get('verified_adaptive_results'):
            from .adaptive_execution import artifact_root
            return artifact_root(host.coordinator, receipt['id'])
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
