"""Local-only data migration must not lose the owner's work."""
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
import unittest

from business_portfolio.tools.local_niches import backup_niches, initialize_niches, restore_niches


class LocalNichesTests(unittest.TestCase):
    def test_fresh_seed_and_no_recreation_after_deletion(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp) / 'repo' / 'business_portfolio'
            (root / 'templates').mkdir(parents=True)
            template = Path(__file__).resolve().parents[2] / 'business_portfolio/templates/default_niches.json'
            shutil.copyfile(template, root / 'templates/default_niches.json')
            self.assertTrue(initialize_niches(root))
            self.assertEqual(len(list((root / 'niches').rglob('NICHE.json'))), 24)
            shutil.rmtree(root / 'niches/creative-products')
            self.assertFalse(initialize_niches(root))
            self.assertFalse((root / 'niches/creative-products').exists())

    def test_verified_backup_restores_missing_files_without_overwriting(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp) / 'repo' / 'business_portfolio'
            record = root / 'niches/example/project/work/example.txt'
            record.parent.mkdir(parents=True)
            record.write_text('original', encoding='utf-8')
            destination = Path(tmp) / 'backup'
            self.assertEqual(backup_niches(root, destination), 1)
            record.unlink()
            self.assertEqual(restore_niches(root, destination), 1)
            self.assertEqual(record.read_text(), 'original')
            record.write_text('new local changes', encoding='utf-8')
            with self.assertRaises(ValueError):
                restore_niches(root, destination)
            self.assertEqual(record.read_text(), 'new local changes')
            with self.assertRaises(ValueError):
                backup_niches(root, root / 'bad-backup')
            (destination / 'niches/example/project/work/example.txt').write_text('corrupted')
            with self.assertRaises(ValueError):
                restore_niches(root, destination)
