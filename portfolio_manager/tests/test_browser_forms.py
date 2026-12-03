from unittest import TestCase
from unittest.mock import Mock

from portfolio_manager.browser_forms import form_target


class BrowserFormTests(TestCase):
    def test_destinations_and_hidden_fields_are_scoped(self):
        element = Mock()
        target = {'url': 'https://example.test/submit', 'label': 'Send',
                  'pairs': [{'name': 'subject', 'value': 'Fixture', 'hidden': False},
                            {'name': 'csrf_token', 'value': 'verification', 'hidden': True}]}
        element.evaluate.return_value = target
        self.assertEqual(form_target(element, 'https://example.test:443'), target)
        for url in ('https://elsewhere.test/submit', 'https://example.test/checkout',
                    'https://example.test/auth', 'https://example.test/submit?secret=1'):
            element.evaluate.return_value = {**target, 'url': url}
            self.assertIsNone(form_target(element, 'https://example.test:443'))
        element.evaluate.return_value = {**target, 'pairs': [{'name': 'secret', 'value': 'x', 'hidden': True}]}
        self.assertIsNone(form_target(element, 'https://example.test:443'))
