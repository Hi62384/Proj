import hashlib
import io
from pathlib import Path
import tarfile
from tempfile import TemporaryDirectory
import unittest

from portfolio_manager.install_node_runtime import MEMBER, install


def archive(data, *, member=MEMBER):
    output = io.BytesIO()
    with tarfile.open(fileobj=output, mode='w:xz') as package:
        entry = tarfile.TarInfo(member)
        entry.size = len(data)
        package.addfile(entry, io.BytesIO(data))
    return output.getvalue()


class Response(io.BytesIO):
    def geturl(self):
        return 'https://nodejs.org/dist/example'


class RuntimeSetupTests(unittest.TestCase):
    def test_installs_only_matching_binary_and_reuses_it(self):
        with TemporaryDirectory() as temp:
            destination = Path(temp) / 'runtime' / 'node'
            binary = b'synthetic runtime'
            digest = hashlib.sha256(binary).hexdigest()
            open_url = lambda *args, **kwargs: Response(archive(binary))
            self.assertEqual(install(destination, expected=digest, open_url=open_url), 'installed')
            self.assertEqual(destination.read_bytes(), binary)
            self.assertEqual(install(destination, expected=digest, open_url=open_url), 'already installed')

    def test_rejects_wrong_hash_and_unexpected_member_without_partial_install(self):
        with TemporaryDirectory() as temp:
            destination = Path(temp) / 'node'
            digest = hashlib.sha256(b'expected').hexdigest()
            for payload in (archive(b'wrong'), archive(b'expected', member='../node')):
                with self.assertRaises(ValueError):
                    install(destination, expected=digest, open_url=lambda *args, **kwargs: Response(payload))
                self.assertFalse(destination.exists())
            destination.write_bytes(b'existing untrusted runtime')
            with self.assertRaisesRegex(ValueError, 'existing Node runtime'):
                install(destination, expected=digest, open_url=lambda *args, **kwargs: self.fail('unexpected download'))
            self.assertEqual(destination.read_bytes(), b'existing untrusted runtime')

    def test_rejects_redirect_outside_official_host(self):
        class Redirect(Response):
            def geturl(self):
                return 'https://example.invalid/runtime'
        with TemporaryDirectory() as temp, self.assertRaisesRegex(ValueError, 'redirected'):
            install(Path(temp) / 'node', expected='0' * 64,
                    open_url=lambda *args, **kwargs: Redirect(archive(b'x')))


if __name__ == '__main__':
    unittest.main()
