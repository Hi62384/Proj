import unittest

from business_portfolio.tools.franchise_hierarchy import FranchiseHierarchy


class FranchiseHierarchyTests(unittest.TestCase):
    def test_deep_mixed_tree_resolves_nearest_franchise(self):
        projects, franchises = [], []
        for index in range(2500):
            record = dict(id=str(index), niche_id='demo',
                          parent_id=str(index - 1) if index else None)
            (franchises if index % 3 == 1 else projects).append(record)
        hierarchy = FranchiseHierarchy(projects, franchises)
        self.assertIsNone(hierarchy.owning_franchise('0'))
        self.assertEqual(hierarchy.owning_franchise('2499'), '2497')
        self.assertEqual(hierarchy.owning_franchise('2497'), '2494')

    def test_legacy_ownership_and_mixed_cycle(self):
        projects = [dict(id='project', niche_id='demo', account_id='franchise')]
        franchise = dict(id='franchise', niche_id='demo')
        self.assertEqual(FranchiseHierarchy(projects, [franchise]).owning_franchise('project'),
                         'franchise')
        with self.assertRaisesRegex(ValueError, 'Circular'):
            FranchiseHierarchy(projects, [dict(franchise, parent_id='project')])
        with self.assertRaisesRegex(ValueError, 'Invalid parent'):
            FranchiseHierarchy(projects, [dict(franchise, parent_id='missing')])
