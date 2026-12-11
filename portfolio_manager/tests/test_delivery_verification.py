import json
import threading
import unittest
from portfolio_manager.delivery_verification import verify_delivery, check_receipt

class DeliveryTests(unittest.TestCase):
    def test_private_result_requires_stable_shared_observation(self):
        target = dict(mode='account', platform='Example', host='example.org', criteria='Receipt confirms submission')
        page = dict(url='https://example.org/receipt/123?private=opaque', observation='obs',
                    title='Receipt', text='Submitted: report.pdf, confirmed')
        url = 'https://example.org/receipt/123'
        args = dict(identity='task-fixture', target=target, title='Report', manifest={'report.pdf':'a'*64},
                    criteria=['Submission confirmed'], instructions='', stop=threading.Event())
        def review(prompt, emit, private):
            self.assertTrue(private)
            self.assertIn('Submitted: report.pdf', prompt)
            self.assertNotIn('private=opaque', prompt)
            return dict(kind='result', summary=json.dumps(dict(verdict='GO', url=url, report='Confirmed submission')))
        with self.assertRaises(ValueError):
            verify_delivery(**args, turn=review)
        receipt = verify_delivery(**args, turn=review, inspect=lambda: page)
        self.assertEqual(receipt['url'], url)
        self.assertNotIn('opaque', json.dumps(receipt))
        with self.assertRaises(ValueError):
            check_receipt(receipt, 'task-fixture', target, {'report.pdf':'b'*64})
        calls = iter([page, dict(page, text='Draft, not submitted')])
        with self.assertRaises(ValueError):
            verify_delivery(**args, turn=review, inspect=lambda: next(calls))
