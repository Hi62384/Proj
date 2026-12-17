"""Project-scoped graphical sessions with private X11 displays and no host input."""
from base64 import b64decode
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import json
import os
from queue import Empty, Full, Queue
import re
import subprocess
from threading import Event, RLock, Thread
from time import monotonic

from .coordinator import _safe_path
from .resources import GRAPHICAL_LIMITS


APPLICATIONS = {'text': ('.md', '.txt'), 'blender': ('.blend',), 'blender_render': ('.blend',)}


class GraphicalSession:
    def __init__(self, distribution):
        self.distribution = distribution
        self.process = self.action = self.closing = None
        self.executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix='graphical-worker')
        self.stop_requested = Event()
        self.messages = Queue(maxsize=2)
        self.active = False
        self.accepts_input = True
        self.agent_shared = False
        self.application = None

    def start(self, application, source, *, cpu_seconds=GRAPHICAL_LIMITS['graphical_cpu_seconds'][2],
              address_mib=GRAPHICAL_LIMITS['graphical_address_mib'][2], reduced=False):
        prefix = []
        flags = 0
        env = {k: v for k, v in os.environ.items() if k.upper() in
               {'SYSTEMROOT', 'WINDIR', 'USERPROFILE', 'SYSTEMDRIVE', 'PATH'}}
        mapped = str(source)
        if os.name == 'nt':
            if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,63}', self.distribution or ''):
                raise ValueError('Configure an isolated Ubuntu WSL distribution.')
            prefix = ['wsl.exe', '-d', self.distribution, '--exec']
            flags = subprocess.CREATE_NO_WINDOW
            env['WSL_UTF8'] = '1'
            try:
                mapped = subprocess.check_output([*prefix, '/usr/bin/wslpath', '-a', '-u', mapped],
                                                 env=env, timeout=20, creationflags=flags,
                                                 stderr=subprocess.STDOUT).decode('utf-8').strip()
            except subprocess.CalledProcessError as error:
                detail = error.output.decode('utf-8', errors='replace').replace('\0', '')
                if 'ERROR_NO_SYSTEM_RESOURCES' in detail:
                    raise RuntimeError('Windows reported insufficient resources to start WSL.') from None
                raise RuntimeError('The configured WSL graphical distribution could not start.') from None
            except subprocess.TimeoutExpired:
                raise RuntimeError('WSL did not respond while opening the graphical worker.') from None
        elif os.sys.platform != 'linux':
            raise ValueError('An isolated Linux graphical runtime is required.')
        if not mapped.startswith('/') or any(char in mapped for char in '\r\n\0'):
            raise ValueError('The isolated project document path could not be resolved.')
        target = '/input/document' + ('.blend' if application.startswith('blender') else '')
        script = Path(__file__).with_name('graphical_child.py').read_text(encoding='utf-8')
        address_bytes = address_mib * 1024 * 1024
        priority = ['/usr/bin/nice', '-n', '10'] if reduced else []
        libraries = []
        if application.startswith('blender'):
            libraries.extend(('--symlink', '/proc/self/mounts', '/etc/mtab'))
            # Ubuntu's BLAS/LAPACK linker names resolve through these exact system links.
            for library in ('libblas', 'liblapack'):
                for arch in ('x86_64-linux-gnu', 'aarch64-linux-gnu'):
                    path = f'/etc/alternatives/{library}.so.3-{arch}'
                    libraries.extend(('--ro-bind-try', path, path))
        command = [*prefix, '/usr/bin/bwrap', '--unshare-all', '--new-session', '--die-with-parent', '--clearenv',
                   '--uid', '0', '--gid', '0', '--cap-drop', 'ALL',
                   '--ro-bind', '/usr', '/usr', '--symlink', 'usr/bin', '/bin',
                   '--symlink', 'usr/lib', '/lib', '--symlink', 'usr/lib64', '/lib64',
                   '--proc', '/proc', '--dev', '/dev', '--size', '134217728', '--tmpfs', '/tmp',
                   '--dir', '/tmp/.X11-unix', '--dir', '/var/lib/xkb',
                   '--ro-bind-try', '/etc/fonts', '/etc/fonts', *libraries, '--ro-bind', mapped, target,
                   '--setenv', 'HOME', '/tmp', '--setenv', 'TMPDIR', '/tmp', '--setenv', 'PATH', '/usr/bin',
                   '--setenv', 'LIBGL_ALWAYS_SOFTWARE', '1', '--setenv', 'LP_NUM_THREADS', '2',
                   '--setenv', 'GALLIUM_DRIVER', 'llvmpipe',
                   '--setenv', 'LANG', 'C.UTF-8', '--chdir', '/tmp',
                   '--', *priority, '/usr/bin/timeout', '--kill-after=3', '1800',
                   '/usr/bin/prlimit', f'--cpu={cpu_seconds}:{cpu_seconds + 1}', f'--as={address_bytes}', '--',
                   '/usr/bin/python3', '-I', '-B', '-c', script, application, str(cpu_seconds), str(address_bytes),
                   '10' if reduced else '0']
        if self.stop_requested.is_set():
            raise ValueError('The graphical worker was stopped.')
        self.process = subprocess.Popen(command, env=env, creationflags=flags, stdin=subprocess.PIPE,
                                        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                        encoding='utf-8', text=True, bufsize=1)

        def receive():
            try:
                for line in self.process.stdout:
                    self.messages.put(json.loads(line), timeout=1)
            except (OSError, ValueError, Full):
                pass
            finally:
                self.active = False

        Thread(target=receive, daemon=True, name='graphical-worker-output').start()
        try:
            ready = self._receive({'blender_render': 80, 'blender': 52}.get(application, 22))
            if not ready.get('ready'):
                raise ValueError('The private display did not open.')
            self.accepts_input = not ready.get('read_only', False)
            self.active = True
            return ready
        except Exception:
            self.close()
            raise

    def _receive(self, timeout):
        deadline = monotonic() + timeout
        while not self.stop_requested.is_set() and monotonic() < deadline:
            try:
                result = self.messages.get(timeout=.12)
            except Empty:
                if self.process.poll() is not None:
                    break
                continue
            if 'error' in result:
                raise ValueError(result['error'])
            return result
        raise RuntimeError('The isolated graphical worker stopped or timed out.')

    def run(self, command):
        if not self.active or self.stop_requested.is_set():
            raise ValueError('Start a graphical worker for this project first.')
        try:
            self.process.stdin.write(json.dumps(command) + '\n')
            self.process.stdin.flush()
            result = self._receive(7)
            if 'png' in result:
                return b64decode(result['png'], validate=True)
            if 'artifact' in result:
                return b64decode(result['artifact'], validate=True)
            return result
        except Exception:
            self.close()
            raise

    def close(self):
        self.stop_requested.set()
        self.active = False
        if self.process is None:
            return
        try:
            if not self.process.stdin.closed:
                self.process.stdin.close()
            self.process.wait(timeout=7)
        except (OSError, subprocess.TimeoutExpired):
            if self.process.poll() is None:
                self.process.kill()
                try:
                    self.process.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    raise RuntimeError('The Linux graphical process did not confirm shutdown.') from None
        finally:
            self.process.stdout.close()


class GraphicalWorkers:
    def __init__(self, coordinator, resources, distribution=None):
        self.coordinator, self.resources = coordinator, resources
        self.distribution = distribution or os.environ.get('PORTFOLIO_GRAPHICAL_WSL_DISTRO', 'Ubuntu')
        self.sessions = {}
        self.lock = RLock()
        self.closed = False

    def _collect(self):
        for project, item in list(self.sessions.items()):
            if item.closing is None and item.action is not None and item.action.done() and not item.active:
                item.closing = item.executor.submit(item.close)
            if item.closing is not None and item.closing.done():
                if item.closing.exception() is not None:
                    continue
                item.executor.shutdown(wait=False)
                del self.sessions[project]

    def start(self, project, application, path):
        records, _ = self.coordinator._catalog()
        record = records.get(project)
        if not record or application not in APPLICATIONS:
            raise ValueError('Select an active project and a supported graphical application.')
        project_file = self.coordinator.portfolio / record['path']
        if project_file.name != 'project.md':
            raise ValueError('Move this older project to the canonical workspace before opening a graphical worker.')
        work = _safe_path(self.coordinator.repo, project_file.parent / 'work')
        source = _safe_path(work, Path(path))
        if (not source.is_file() or source.suffix.lower() not in APPLICATIONS[application]
                or source.stat().st_size > (2 << 20 if application == 'text' else 256 << 20)):
            raise ValueError('Choose a supported document in the selected project work folder.')
        with self.lock:
            control = self.coordinator.control()
            if self.closed or control['stopped'] or control['emergency']:
                raise ValueError('Resume Portfolio Manager before starting a graphical worker.')
            self._collect()
            if project in self.sessions:
                raise ValueError('This project already has a graphical worker.')
            limits = self.resources.snapshot()
            if limits.get('memory_pressure'):
                raise ValueError('Available host RAM is below the configured floor.')
            if len(self.sessions) >= limits['effective_graphical']:
                raise ValueError('The graphical worker limit is reached.')
            item = self.sessions[project] = GraphicalSession(self.distribution)
            item.application = application
            item.action = item.executor.submit(item.start, application, source,
                                                cpu_seconds=limits['graphical_cpu_seconds'],
                                                address_mib=limits['graphical_address_mib'], reduced=limits['reduced'])
            return item.action

    def command(self, project, operation, **arguments):
        with self.lock:
            self._collect()
            item = self.sessions.get(project)
            if not item or not item.active or item.closing is not None:
                raise ValueError('This project has no active graphical worker.')
            if not item.action.done():
                raise ValueError('This project’s graphical worker is busy.')
            if operation not in {'screenshot', 'click', 'key', 'type', 'export'}:
                raise ValueError('Choose a supported graphical worker operation.')
            if operation == 'export' and (set(arguments) != {'format'} or not (
                    (item.application == 'blender' and arguments['format'] == 'blend') or
                    (item.application == 'blender_render' and arguments['format'] == 'png'))):
                raise ValueError('This graphical worker cannot export that output.')
            if operation not in {'screenshot', 'export'} and not item.accepts_input:
                raise ValueError('This worker shows a rendered preview.')
            item.action = item.executor.submit(item.run, {**arguments, 'operation': operation})
            return item.action

    def active(self, project):
        with self.lock:
            self._collect()
            item = self.sessions.get(project)
            return bool(item and item.active and item.closing is None)

    def busy(self, project):
        with self.lock:
            self._collect()
            return project in self.sessions

    def accepts_input(self, project):
        with self.lock:
            item = self.sessions.get(project)
            return bool(item and item.active and item.accepts_input and item.closing is None)

    def share_with_agent(self, project, enabled):
        if type(enabled) is not bool:
            raise ValueError('Choose whether to share this display with its project worker.')
        with self.lock:
            item = self.sessions.get(project)
            if not item or not item.active or item.closing is not None:
                raise ValueError('Start the graphical worker before sharing its display.')
            item.agent_shared = enabled

    def shared_with_agent(self, project):
        with self.lock:
            item = self.sessions.get(project)
            return bool(item and item.active and item.closing is None and item.agent_shared)

    def agent_command(self, project, operation, **arguments):
        with self.lock:
            if not self.shared_with_agent(project):
                raise ValueError('The owner has not shared this project display with its worker.')
            if operation == 'screenshot':
                valid = not arguments
            elif operation == 'click':
                valid = (set(arguments) == {'x', 'y'} and type(arguments['x']) is int and
                         type(arguments['y']) is int and 0 <= arguments['x'] < 800 and 0 <= arguments['y'] < 600)
            elif operation == 'key':
                valid = set(arguments) == {'key'} and arguments['key'] in {'Return', 'Escape', 'Tab', 'Left', 'Right', 'Up', 'Down'}
            elif operation == 'type':
                value = arguments.get('text')
                valid = (set(arguments) == {'text'} and isinstance(value, str) and 0 < len(value) <= 1000
                         and value.isascii() and value.isprintable())
            elif operation == 'export':
                item = self.sessions[project]
                valid = (set(arguments) == {'format'} and
                         ((item.application == 'blender' and arguments['format'] == 'blend') or
                          (item.application == 'blender_render' and arguments['format'] == 'png')))
            else:
                valid = False
            if not valid:
                raise ValueError('Invalid isolated graphical worker command.')
            return self.command(project, operation, **arguments)

    def cleanup_error(self, project):
        with self.lock:
            item = self.sessions.get(project)
            if item and item.closing is not None and item.closing.done() and item.closing.exception() is not None:
                return 'Worker shutdown could not be confirmed. Its slot remains reserved.'
            return ''

    def stop(self, project):
        with self.lock:
            item = self.sessions.get(project)
            if item and item.closing is None:
                item.stop_requested.set()
                item.closing = item.executor.submit(item.close)

    def stop_all(self):
        with self.lock:
            for project in self.sessions:
                self.stop(project)

    def close(self):
        with self.lock:
            self.closed = True
            self.stop_all()
            for item in self.sessions.values():
                item.executor.shutdown(wait=False)
