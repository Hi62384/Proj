"""Task Tracker's shared RelayJob in a separate isolated Python interpreter."""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import threading
from types import SimpleNamespace
from uuid import uuid4

NAME = 'tracker_devtools'
TOOL = dict(type='function', name=NAME, description=(
    'Task Tracker DevTools. Prefer compact grouped source operations. Pass request as JSON string. '
    '{"op":"open","files":["relative/path.py"]} gives revision refs. '
    '{"op":"patch","edits":[["ref","unique literal","replacement"]]} stages edits on writable drafts. '
    '{"op":"multi_search","terms":["literal"]} searches approved files. Use discover or help for more.'),
    inputSchema=dict(type='object', properties={'request': {'type': 'string'}},
                     required=['request'], additionalProperties=False))
HOME = Path.home() / 'Documents' / 'Downloads' / 'TaskTracker Codex' / 'shared_devtools'
READ = 'discover help summary profile metrics inspect multi_search context read check outline impact page batch snapshot diff'
WRITE = 'edit method structured history undo repair'


def send(stream, data):
    stream.write(json.dumps(data, ensure_ascii=True).encode() + b'\n')
    stream.flush()


def serve():
    # Only the installed engine is on the helper's import path, never the job's checkout.
    sys.path.insert(0, str(HOME))
    from portfolio import RelayJob
    from engine import VERSION
    if VERSION.split('.')[0] != '1':
        raise RuntimeError('Unsupported shared DevTools version.')
    reader, writer = sys.stdin.buffer, sys.stdout.buffer
    config = json.loads(reader.readline())

    def relay(args):
        send(writer, {'relay': args})
        reply = json.loads(reader.readline())
        if 'result' not in reply:
            raise ValueError('Scoped file request denied.')
        return reply['result']

    workspace = SimpleNamespace(root=config['root'], paths=frozenset(config['files']),
                                active=lambda: True, lock=threading.RLock())
    ops = READ.split() + (WRITE.split() if config['write'] else [])
    job = RelayJob(workspace, relay, workspace.paths, uuid4().hex, config['role'], ops,
                   state=config['state'], write=config['write'], limit=24000, max_calls=250)
    for line in reader:
        result = job.call_extra(NAME, json.loads(line))
        send(writer, {'result': result})


def approved(names):
    return {p for p in names if len(p) <= 220 and Path(p).name.lower() not in
            {'project.md', 'agents.md', 'project.json', 'niche.json', 'task.json'}
            and all(re.fullmatch(r'[\w ()@+.-]+', part) and not part.startswith('.')
                    and not part.lower().startswith(('credentials', 'auth.json', 'secrets.', 'node_modules', '__pycache__'))
                    for part in p.split('/'))}


class Session:
    def __init__(self, root, files, writable, callback, state, stop):
        self.files = approved(files)
        self.write = self.files.intersection(writable)
        self.callback = callback
        self.stop = stop
        self.config = dict(root=str(root), files=sorted(self.files), write=sorted(self.write),
                           role='worker' if self.write else 'verifier', state=str(state))
        self.child = None

    def close(self):
        if self.child:
            child, self.child = self.child, None
            child.stdin.close()
            try:
                child.wait(timeout=1)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait()
            finally:
                child.stdout.close()

    def request(self, args):
        if self.stop.is_set():
            return dict(ok=False, error='CANCELLED')
        if self.child is None:
            exe = Path(sys.executable)
            if exe.name.lower() == 'pythonw.exe':
                exe = exe.with_name('python.exe')
            self.child = subprocess.Popen([str(exe), '-I', '-B', str(Path(__file__).resolve())],
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, cwd=HOME,
                creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
            send(self.child.stdin, self.config)
        child = self.child
        timeout = threading.Timer(35, child.kill)
        timeout.start()
        try:
            send(child.stdin, args)
            while True:
                packet = json.loads(child.stdout.readline(8_000_000))
                if self.stop.is_set():
                    child.kill()
                    return dict(ok=False, error='CANCELLED')
                if 'result' in packet:
                    return packet['result']
                request = packet['relay']
                name, op = request['path'], request['operation']
                if (op == 'read' and name in self.files) or (op == 'write' and name in self.write):
                    try:
                        send(child.stdin, {'result': self.callback(request)})
                        continue
                    except (ValueError, RuntimeError, OSError):
                        pass
                send(child.stdin, {'denied': True})
        finally:
            timeout.cancel()


@contextmanager
def bind(workspace, state, stop):
    grant = getattr(workspace, 'tracker_grant', None)
    if not grant or not state or not (HOME / 'portfolio.py').is_file():
        yield workspace
        return
    try:
        root, files, writable, callback = grant()
    except (OSError, ValueError, subprocess.SubprocessError):
        yield workspace
        return
    session = Session(root, files, writable, callback, Path(state).parent / 'tracker-state', stop)
    if not session.files or len(session.files) > 1000:
        yield workspace
        return
    previous = getattr(workspace, 'call_extra', None)
    tools = getattr(workspace, 'extra_tools', {})

    def dispatch(name, args):
        if name != NAME:
            return previous(name, args)
        try:
            if stop.is_set():
                return dict(ok=False, error='CANCELLED')
            if hasattr(workspace, 'research_rows'):
                from .research_tools import TOOLS, dispatch as research_dispatch
                request = json.loads(args.get('request', '{}'))
                if isinstance(request, dict) and request.get('op') in TOOLS:
                    result = research_dispatch(workspace, request)
                    workspace.tracker_ops.append(request['op'])
                    return result
            result = session.request(args)
            if result.get('ok') and hasattr(workspace, 'tracker_ops'):
                op = json.loads(args['request']).get('op')
                if op == 'discover' and hasattr(workspace, 'research_rows'):
                    result['research_ops'] = list(TOOLS)
                if op in READ.split() + WRITE.split() + ['open', 'patch']:
                    workspace.tracker_ops.append(op)
            return result
        except (TypeError, ValueError, KeyError) as error:
            return dict(ok=False, error=str(error)[:180])
        except OSError:
            session.close()
            return dict(ok=False, error='Tracker unavailable. Use scoped relay_workspace.')

    workspace.extra_tools = {**tools, NAME: TOOL}
    workspace.call_extra = dispatch
    try:
        yield workspace
    finally:
        workspace.extra_tools, workspace.call_extra = tools, previous
        session.close()


if __name__ == '__main__':
    serve()
