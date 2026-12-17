"""Recurring inbox checks use disposable franchise profiles and local fixtures."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event, Thread
import unittest
from unittest.mock import patch

from portfolio_manager.communications import _message
from portfolio_manager.integration import ManagerHost
from portfolio_manager.tests.test_communications import ORIGINAL
from portfolio_manager.tests.test_runner import _record
from portfolio_manager.website_inbox import ProfileBusy, validate_page


class InboxTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        _record(root/'repo','DEMO-001')
        self.host = ManagerHost(root/'repo', root/'state')
        self.addCleanup(self.host.close)
        self.account = self.host.income_accounts.create('N-demo','Channel')
        self.jobs = self.host.schedules
        self.now = 1800000000
        self.jobs.clock = lambda: self.now
        self.sources = self.jobs.sources
        self.inbox = self.host.communications

    def web(self, url='https://example.org/notifications', selector=''):
        return self.sources.connect(self.account,'website','News',url=url,selector=selector)

    def mail(self, username='user@example.org'):
        return self.sources.connect(self.account,'email','Orders',host='imap.example.org',
                                    username=username,folder='INBOX',password='synthetic-password')

    def drain(self):
        for _ in range(12):
            self.jobs.tick()
            if not self.sources.active:
                return
            for _,_,job in list(self.sources.active.values()):
                job.result(timeout=65)
        self.fail('Checks repeated before their due time')

    def test_all_sources_share_one_inbox_without_duplicate_alerts(self):
        self.web()
        self.web('https://other.example.org/inbox')
        self.mail()
        self.mail('second@example.org')
        self.inbox.fetcher = lambda host,user,*args: [_message(ORIGINAL,user,'1')]
        with patch.object(self.host.account_browsers,'notification_rows',return_value=[['id','New item','']]) as check:
            self.drain()
            check.assert_not_called()
            self.jobs.set_manager(self.account, True)
            self.drain()
            self.assertEqual(check.call_count,2)
            self.assertEqual(len(self.inbox.messages(self.account)),4)
            self.assertEqual(len([r for r in self.jobs.notifications() if r['kind']=='Inbox']),4)
            self.now += 15*60
            self.drain()
            self.assertEqual(check.call_count,4)
            self.assertEqual(len(self.inbox.messages(self.account)),4)
            self.jobs.set_manager(self.account,False)
            self.assertFalse(self.sources.secrets)
            self.now += 15*60
            self.drain()
            self.assertEqual(check.call_count,4)
        self.assertNotIn(b'synthetic-password',self.host.coordinator.db_path.read_bytes())

    def test_stop_interrupts_pending_sources_and_rejects_late_results(self):
        self.jobs.set_manager(self.account, True)
        entered, finish = Event(), Event()
        def late(*args, **kwargs):
            entered.set()
            finish.wait(5)
            return [['late','Do not import','']]
        with patch.object(self.host.account_browsers,'notification_rows',side_effect=late):
            self.web()
            self.jobs.tick()
            self.assertTrue(entered.wait(4))
            self.jobs.set_manager(self.account,False)
            finish.set()
            self.drain()
            self.assertEqual(self.inbox.messages(self.account),[])
            self.host.emergency_stop()
            self.jobs.set_manager(self.account,True)
            self.assertFalse(self.jobs.tick())

    def test_reenable_checks_every_active_source_and_preserves_reviews(self):
        self.web()
        self.sources.connect(self.account,'feed','Marketplace')
        feed = self.inbox.feed_directory(self.account)/'events.json'
        feed.write_text('[{"platform":"Shop","id":"42","subject":"Order","body":"Example"}]')
        with patch.object(self.host.account_browsers,'notification_rows',return_value=[['','Alert 3m ago','']]) as check:
            self.jobs.set_manager(self.account,True)
            self.drain()
            self.assertEqual(len(self.inbox.messages(self.account)),2)
            for row in self.inbox.messages(self.account):
                self.inbox.review(self.account,row['id'])
            self.jobs.set_manager(self.account,False)
            check.return_value = [['','Alert 5m ago','']]
            self.jobs.set_manager(self.account,True)
            self.drain()
            self.assertEqual(check.call_count,2)
            self.assertEqual(len(self.inbox.messages(self.account)),2)
            self.assertFalse([r for r in self.jobs.notifications() if r['kind']=='Inbox'])

    def test_disconnected_source_cannot_commit_pending_results(self):
        self.jobs.set_manager(self.account,True)
        ident = self.web()
        read, release = Event(), Event()
        def late(*args,**kwargs):
            read.set()
            release.wait(5)
            return [['id','Should be ignored','']]
        with patch.object(self.host.account_browsers,'notification_rows',side_effect=late):
            self.jobs.tick()
            self.assertTrue(read.wait(5))
            self.sources.change(self.account,ident,'remove')
            release.set()
            self.drain()
        self.assertFalse(self.inbox.messages(self.account))

    def test_failure_isolation_pause_and_remove(self):
        ident = self.web()
        other = self.host.income_accounts.create('N-demo','Second')
        self.mail()
        self.jobs.set_manager(self.account,True)
        self.inbox.fetcher = lambda *args: [_message(ORIGINAL,'fixture','1')]
        with self.assertRaises(ValueError):
            self.sources.change(other,ident,'remove')
        with patch.object(self.host.account_browsers,'notification_rows',side_effect=RuntimeError('sensitive')) as check:
            self.drain()
            self.assertNotIn('sensitive',str(self.sources.list(self.account)))
            self.assertEqual(len(self.inbox.messages(self.account)),1)
            self.sources.change(self.account,ident,'pause')
            self.now += 3600
            self.drain()
            self.assertEqual(check.call_count,1)
            self.sources.change(self.account,ident,'resume')
            self.drain()
            self.assertEqual(check.call_count,2)
            self.sources.change(self.account,ident,'remove')
            self.assertEqual(len(self.sources.list(self.account)),1)
            self.assertFalse(self.inbox.messages(other))

    def test_reject_sensitive_urls_and_unexpected_config(self):
        for url in ['file:///a','https://user:pass@example.org/', 'https://example.org/a?token=abc',
                    'https://example.org/logout','https://example.org/#token','http://example.org/']:
            with self.assertRaises(ValueError):
                validate_page(url)
        with self.assertRaises(ValueError):
            self.sources.connect(self.account,'website','Label',url='https://example.org',selector='',secret='x')

    @unittest.skipUnless(os.environ.get('PM_TEST_CHROMIUM')=='1','Explicit local browser fixture')
    def test_real_web_alerts_use_isolated_profile_and_cannot_send(self):
        class Site(BaseHTTPRequestHandler):
            def log_message(self,*args):
                pass
            def do_GET(self):
                self.server.reads.append((self.path,self.headers.get('Cookie')))
                self.send_response(200)
                self.send_header('Content-Type','text/html')
                if self.path=='/start':
                    self.send_header('Set-Cookie','session=example; Path=/; Max-Age=3600')
                self.end_headers()
                self.wfile.write(b"""<main><div data-notification-id="42">Updated video</div>
                    <div class="custom">New order</div><script>
                    if(location.pathname!='/start')fetch('/submit',{method:'POST'})
                    </script></main>""")
            def do_POST(self):
                self.server.sent = True
                self.send_error(405)
        with ThreadingHTTPServer(('127.0.0.1',0),Site) as site:
            site.reads,site.sent = [],False
            Thread(target=site.serve_forever,daemon=True).start()
            try:
                url = f'http://127.0.0.1:{site.server_port}'
                browsers = self.host.account_browsers
                browsers.navigate(self.account,url+'/start').result(timeout=60)
                with self.assertRaises(ProfileBusy):
                    browsers.notification_rows(self.account,url+'/alerts','',Event())
                browsers.stop(self.account)
                from portfolio_manager.tests.test_runner import _wait
                _wait(lambda: browsers.status(self.account)=='closed')
                self.web(url+'/alerts')
                self.web(url+'/orders','.custom')
                self.jobs.set_manager(self.account,True)
                self.drain()
                self.assertEqual({r['subject'] for r in self.inbox.messages(self.account)},
                                 {'Updated video','New order'},self.sources.list(self.account))
                self.assertIn(('/alerts','session=example'),site.reads)
                self.assertFalse(site.sent)
                self.assertEqual(browsers.session_count(),0)
            finally:
                site.shutdown()
