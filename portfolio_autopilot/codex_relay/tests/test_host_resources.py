import unittest
from unittest.mock import patch

from portfolio_autopilot.codex_relay.diagnostics import protocol_error
from portfolio_autopilot.codex_relay.host_resources import startup_advice


class HostResourceTests(unittest.TestCase):
    def test_commit_headroom_is_distinguished_from_available_ram(self):
        counters = {'physical_available_mib': 8192, 'commit_headroom_mib': 128,
                    'commit_limit_mib': 32768}
        with patch('portfolio_autopilot.codex_relay.diagnostics.memory_snapshot', return_value=counters):
            result = protocol_error('WSL2', {'message': 'Wsl/Service/CreateInstance/0x800705af'})
        self.assertEqual(result.category, 'environment.wsl_resources')
        self.assertIn('8192 MiB', result.action)
        self.assertIn('128 MiB', result.action)
        self.assertNotIn('80%', result.action)

    def test_unavailable_counters_do_not_invent_memory_usage(self):
        self.assertIn('unavailable', startup_advice({}))


if __name__ == '__main__':
    unittest.main()
