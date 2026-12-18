"""Optional hosted check with an empty controller, one public page and no creation."""
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event

from portfolio_manager.integration import ManagerHost
from portfolio_manager.tests.test_runner import _record


def check():
    with TemporaryDirectory() as temp:
        root = Path(temp)
        _record(root/'repo', 'DEMO-001')
        host = ManagerHost(root/'repo',root/'private')
        try:
            role = 'Skeptic'
            request = dict(niche='demo', days=1, budget='0', model='service', instructions=(
                'Tiny public evidence test. Open https://www.iana.org/help/example-domains directly. '
                'Check whether example.com can be registered for a new brand. Cite the direct URL. '
                'Return one Risk observation with this source in tests. Keep the summary under 100 words.'))
            jobs = host.research
            answer, urls = jobs._pass('fictional',role,request,Event(),'.')
            assert answer['kind']=='result' and urls
            assert any(r['kind']=='Risk' and r['opened'] for r in jobs.library.rows()), 'Missing opened observation'
            assert jobs.library.context('.','example.com','demo')
            print('Hosted direct page open, observation capture and recall passed.')
        finally:
            host.close()


if __name__ == '__main__':
    check()
