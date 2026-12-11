import json
import tempfile
import unittest
from pathlib import Path

from portfolio_manager.public_execution import validate_targets, verify_result, read_receipt


class PublicTargetTests(unittest.TestCase):
    def setUp(self):
        self.target = dict(platform='Example Store', host='example.org', criteria='Public product page is accessible')
        self.claim = dict(project_id='P-001', task_id='release-01', record_sha256='a'*64,
                          task=dict(id='release-01', verification=dict(kind='public_target',
                          phase='working_phase_3', target=self.target, record_sha256='a'*64)))
        self.url = 'https://example.org/products/actual-product'
        self.response = dict(kind='result', summary=json.dumps({'url': self.url}))

    def test_requires_all_target_fields(self):
        self.assertEqual(validate_targets({'release': [self.target], 'marketing': [self.target]})['release'], [self.target])
        for bad in ({'release': [self.target], 'marketing': []},
                    {'release': [dict(self.target, host='127.0.0.1')], 'marketing': [self.target]}):
            with self.assertRaises(ValueError):
                validate_targets(bad)

    def test_requires_exact_direct_open(self):
        def verdict(prompt, emit):
            emit('RESEARCH_SOURCE_OPENED', 'https://example.org/other')
            return dict(kind='result', summary=json.dumps(dict(verdict='GO', url=self.url, report='Looks good')))
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(ValueError):
                verify_result(self.claim, self.response, verdict, tmp)
            self.assertFalse(list(Path(tmp).iterdir()))

    def test_verified_result_bound_to_target_and_project(self):
        def verdict(prompt, emit):
            emit('RESEARCH_SOURCE_OPENED', self.url)
            return dict(kind='result', summary=json.dumps(dict(verdict='GO', url=self.url, report='Public listing matches project.')))
        with tempfile.TemporaryDirectory() as tmp:
            result = verify_result(self.claim, self.response, verdict, tmp)
            self.assertEqual(result['kind'], 'verified_public_target')
            self.assertEqual(read_receipt(result['path'], 'P-001', self.claim['task'])['url'], self.url)
            with self.assertRaises(ValueError):
                read_receipt(result['path'], 'OTHER-001', self.claim['task'])

    def test_wrong_host_and_homepage_are_not_evidence(self):
        for url in ('https://example.org/', 'https://example.org.evil.com/product',
                    'https://example.org/product?token=secret'):
            with tempfile.TemporaryDirectory() as tmp, self.assertRaises(ValueError):
                verify_result(self.claim, dict(summary=json.dumps({'url':url})), lambda *_: None, tmp)
