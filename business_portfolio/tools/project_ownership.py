"""Resolve account ownership through the canonical project parent graph."""
import re


def account_owner(project, records):
    """Return the explicit or inherited account ID, rejecting inconsistent ancestry."""
    owner = None
    seen = set()
    while project is not None:
        ident = project['id']
        if ident in seen:
            raise ValueError('Circular project ownership.')
        seen.add(ident)
        value = project.get('account_id')
        parent = project.get('parent_project')
        if 'parent_id' in project and project['parent_id'] != (parent or value):
            raise ValueError(f'Conflicting structural parent fields on {ident}.')
        if value is not None:
            if not isinstance(value, str) or not re.fullmatch(r'account-[0-9a-f]{32}', value):
                raise ValueError(f'Invalid account identity on {ident}.')
            if owner is not None and owner != value:
                raise ValueError(f'Conflicting account ownership on {ident}.')
            owner = value
        if parent is not None and parent not in records:
            raise ValueError(f'Unknown parent project for {ident}.')
        project = records.get(parent)
    return owner
