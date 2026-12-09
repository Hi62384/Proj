import unittest

from portfolio_autopilot.codex_relay.model_catalog import read_catalog


class ModelCatalogTests(unittest.TestCase):
    def test_reads_all_pages_and_supported_effort_without_inventing_models(self):
        class RPC:
            def __init__(self):
                self.calls = []
            def request(self, name, params):
                self.calls.append((name, params))
                if len(self.calls) == 1:
                    return {'data': [{'model': 'example-one', 'displayName': 'Example One',
                                      'supportedReasoningEfforts': [{'reasoningEffort': 'high'}]},
                                     {'model': 'hidden', 'hidden': True}], 'nextCursor': 'two'}
                return {'data': [{'model': 'example-two', 'displayName': 'Example Two',
                                  'isDefault': True, 'supportedReasoningEfforts': ['low']}],
                        'nextCursor': None}
        rpc = RPC()
        rows = read_catalog(rpc)
        self.assertEqual([r['id'] for r in rows], ['example-one', 'example-two'])
        self.assertEqual(rows[0]['label'], 'Example One')
        self.assertEqual(rows[0]['efforts'], ['high'])
        self.assertEqual(rpc.calls[1], ('model/list', {'limit': 100, 'cursor': 'two'}))
