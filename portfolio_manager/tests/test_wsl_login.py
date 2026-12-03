from pathlib import PurePosixPath
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from portfolio_manager import wsl_login


class WslLoginTests(unittest.TestCase):
    def test_uses_configured_relay_home_and_official_device_login_without_shell(self):
        home = PurePosixPath('/home/example/.local/share/codex-relay/codex-home')
        binary = home.parent / 'runtime/version/codex'
        with patch.object(wsl_login.os, 'name', 'nt'), \
             patch.object(wsl_login, '_owner_config', return_value=('Ubuntu', home, binary)), \
             patch.object(wsl_login.subprocess, 'run', return_value=SimpleNamespace(returncode=0)) as run:
            self.assertEqual(wsl_login.main(), 0)
        args = run.call_args.args[0]
        self.assertEqual(args, ['wsl.exe', '-d', 'Ubuntu', '--exec', '/usr/bin/env',
                                'CODEX_HOME=' + str(home), str(binary), 'login', '--device-auth'])
        self.assertNotIn('shell', run.call_args.kwargs)
        self.assertNotIn('WSLENV', run.call_args.kwargs['env'])

    def test_missing_configuration_does_not_launch_login(self):
        with patch.object(wsl_login.os, 'name', 'nt'), \
             patch.object(wsl_login, '_owner_config', return_value=None), \
             patch.object(wsl_login.subprocess, 'run') as run:
            self.assertEqual(wsl_login.main(), 1)
        run.assert_not_called()
