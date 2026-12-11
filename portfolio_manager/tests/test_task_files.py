import base64
import hashlib
import tempfile
import unittest
from pathlib import Path
from portfolio_manager.task_files import TaskFiles, CHUNK, inspect_file


class TaskFileTests(unittest.TestCase):
    def test_binary_round_trip_and_independent_full_read(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            name = 'deliverables/image.png'
            raw = b'\x89PNG\r\n\x1a\n' + b'\x00' * (CHUNK + 14)
            work = TaskFiles(root, [name], root/'staging', lambda: True)
            for offset in range(0, len(raw), CHUNK):
                chunk = raw[offset:offset+CHUNK]
                work.call(dict(operation='write', path=name, offset=offset, sha256='new',
                               data=base64.b64encode(chunk).decode(), final=offset+len(chunk)==len(raw)))
            self.assertEqual((root/name).read_bytes(), raw)
            sha = hashlib.sha256(raw).hexdigest()
            self.assertEqual(inspect_file(root/name), sha)
            review = TaskFiles(root, [name], root/'review', lambda: True, readonly=True)
            args = dict(operation='read', path=name, offset=0, sha256=sha, data='', final=False)
            first = review.call(args)
            self.assertFalse(review.reviewed)
            review.call(dict(args, offset=first['next_offset']))
            self.assertEqual(review.reviewed[name], sha)
            with self.assertRaises(ValueError):
                review.call(dict(args, operation='write'))
            with self.assertRaises(ValueError):
                review.call(dict(args, path='deliverables/other.png'))

    def test_unfinished_write_is_never_published(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            name = 'deliverables/note.txt'
            work = TaskFiles(root, [name], root/'staging', lambda: True)
            work.call(dict(operation='write', path=name, offset=0, sha256='new',
                           data=base64.b64encode(b'draft').decode(), final=False))
            self.assertFalse((root/name).exists())
            work.close()
            self.assertFalse(list((root/'staging').iterdir()))


    def test_read_hash_covers_actual_returned_bytes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            name = 'deliverables/raw.bin'
            path = root/name
            path.parent.mkdir()
            raw = b'a' * (CHUNK+17)
            path.write_bytes(raw)
            sha = hashlib.sha256(raw).hexdigest()
            review = TaskFiles(root, [name], root/'review', lambda: True, readonly=True)
            args = dict(operation='read', path=name, offset=0, sha256=sha, data='', final=False)
            first = review.call(args)
            path.write_bytes(b'b'+raw[1:])
            with self.assertRaises(ValueError):
                review.call(dict(args, offset=first['next_offset']))
            self.assertFalse(review.reviewed)
