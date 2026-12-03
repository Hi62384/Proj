"""Structural parent validation and nearest-franchise ownership."""


class FranchiseHierarchy:
    def __init__(self, projects, franchises):
        self.parents = {}
        self.franchises = set()
        niches = {}
        for records, is_franchise in ((projects, False), (franchises, True)):
            for record in records:
                ident = record['id']
                if ident in self.parents:
                    raise ValueError(f'Duplicate record ID: {ident}')
                parent = record.get('parent_id')
                if not is_franchise and 'parent_id' not in record:
                    parent = record.get('parent_project') or record.get('account_id')
                self.parents[ident] = parent
                niches[ident] = record['niche_id']
                if is_franchise:
                    self.franchises.add(ident)
        for ident, parent in self.parents.items():
            if parent is not None and (parent not in niches or niches[parent] != niches[ident]):
                raise ValueError(f'Invalid parent for {ident}: {parent}')
        self.owners = {}
        for ident in self.parents:
            chain, seen = [], set()
            current = ident
            while current is not None and current not in self.owners:
                if current in seen:
                    raise ValueError(f'Circular record hierarchy at {current}')
                seen.add(current)
                chain.append(current)
                current = self.parents[current]
            for node in reversed(chain):
                self.owners[node] = current if current in self.franchises else self.owners.get(current)
                current = node

    def owning_franchise(self, ident):
        """Return the nearest enclosing franchise, excluding the record itself."""
        return self.owners[ident]
