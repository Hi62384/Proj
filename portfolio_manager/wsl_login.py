"""Owner-initiated official device login for the configured WSL relay home."""
from __future__ import annotations

import os
import subprocess

from .runner_wsl import _owner_config


def command():
    if os.name != 'nt':
        raise ValueError('This sign-in helper requires the configured Windows WSL runtime.')
    configured = _owner_config()
    if configured is None:
        raise ValueError('The WSL relay runtime has not been configured.')
    distro, home, binary = configured
    return ['wsl.exe', '-d', distro, '--exec', '/usr/bin/env',
            'CODEX_HOME=' + str(home), str(binary), 'login', '--device-auth']


def main():
    try:
        args = command()
    except ValueError as error:
        print(str(error))
        return 1
    print('Stop active Portfolio Manager and Relay workers first. Sign in to the dedicated WSL relay login.', flush=True)
    print('Follow the official device sign-in instructions below; do not paste login codes into a chat.', flush=True)
    allowed = {'SYSTEMROOT', 'WINDIR', 'PATH', 'USERPROFILE', 'APPDATA', 'LOCALAPPDATA', 'SYSTEMDRIVE'}
    env = {key: value for key, value in os.environ.items() if key.upper() in allowed}
    try:
        return subprocess.run(args, env=env, check=False).returncode
    except OSError:
        print('Could not start WSL. Check that the configured distribution is available.')
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
