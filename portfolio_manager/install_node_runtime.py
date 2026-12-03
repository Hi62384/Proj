"""Install the pinned Linux Node executable used by isolated development tests."""
from hashlib import sha256
import os
from pathlib import Path
import tarfile
import tempfile
from urllib.parse import urlsplit
from urllib.request import urlopen

from business_portfolio.tools.build_browser import linked_input
from .development import _PRIVATE_NODE, _PRIVATE_NODE_SHA256

URL = 'https://nodejs.org/dist/v22.23.5/node-v22.23.5-linux-x64.tar.xz'
MEMBER = 'node-v22.23.5-linux-x64/bin/node'
MAX_ARCHIVE = 80 * 1024 * 1024
MAX_BINARY = 160 * 1024 * 1024


def _digest(path):
    with path.open('rb') as source:
        return sha256(source.read(MAX_BINARY + 1)).hexdigest()


def install(destination=_PRIVATE_NODE, *, expected=_PRIVATE_NODE_SHA256, open_url=urlopen):
    destination = Path(destination)
    if destination.is_symlink() or (destination.exists() and linked_input(destination)):
        raise ValueError('The runtime destination cannot be a link.')
    if destination.exists():
        if not destination.is_file() or destination.stat().st_size > MAX_BINARY or _digest(destination) != expected:
            raise ValueError('The existing Node runtime failed its integrity check; review it before setup.')
        return 'already installed'
    # A linked parent could redirect installation outside the intended location.
    for part in (destination.parent, *destination.parent.parents):
        if part.is_symlink() or (part.exists() and linked_input(part)):
            raise ValueError('The Node runtime directory cannot contain a link.')
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=destination.parent, prefix='node-install-') as temporary:
        archive = Path(temporary) / 'node.tar.xz'
        with open_url(URL, timeout=45) as response, archive.open('xb') as output:
            final = urlsplit(response.geturl())
            if final.scheme != 'https' or final.hostname != 'nodejs.org' or final.username or final.password:
                raise ValueError('The Node download redirected outside nodejs.org.')
            size = 0
            while True:
                chunk = response.read(1024 * 1024)
                if not chunk:
                    break
                size += len(chunk)
                if size > MAX_ARCHIVE:
                    raise ValueError('The Node download exceeded its size limit.')
                output.write(chunk)
        candidate = Path(temporary) / 'node'
        with tarfile.open(archive, mode='r:xz') as package:
            matches = [entry for entry in package if entry.name == MEMBER]
            if len(matches) != 1 or not matches[0].isfile() or not 0 < matches[0].size <= MAX_BINARY:
                raise ValueError('The Node archive does not contain the expected executable.')
            source = package.extractfile(matches[0])
            if source is None:
                raise ValueError('The Node executable could not be read.')
            digest = sha256()
            with source, candidate.open('xb') as output:
                while chunk := source.read(1024 * 1024):
                    digest.update(chunk)
                    output.write(chunk)
            if digest.hexdigest() != expected:
                raise ValueError('The downloaded Node executable failed its integrity check.')
        candidate.chmod(0o755)
        # Never replace a runtime created by another setup process.
        try:
            os.link(candidate, destination)
        except FileExistsError:
            if (destination.is_symlink() or not destination.is_file() or linked_input(destination)
                    or destination.stat().st_size > MAX_BINARY or _digest(destination) != expected):
                raise ValueError('Another setup process changed the Node runtime.') from None
    return 'installed'


def main():
    try:
        print('Isolated Node runtime: ' + install())
    except (OSError, ValueError, tarfile.TarError) as error:
        print('Isolated Node runtime unavailable: ' + str(error)[:300])
        print('JavaScript project tests require Node 22+ in Ubuntu or a verified private runtime.')
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
