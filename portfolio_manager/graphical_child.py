"""Trusted command loop for a single program in a private X11 namespace."""
import base64
import json
import os
from pathlib import Path
import resource
import select
import signal
import struct
import subprocess
import sys
from time import monotonic, sleep
import zlib


WIDTH, HEIGHT = 800, 600
APPLICATIONS = {
    'text': ('/usr/bin/xmessage', '-file', '/input/document', '-buttons', 'Close:0',
             '-default', 'Close', '-geometry', '760x500+8+8'),
    'blender': ('/usr/bin/blender', '--factory-startup', '--disable-autoexec', '/input/document.blend'),
}


def emit(value):
    print(json.dumps(value, separators=(',', ':')), flush=True)


def screenshot():
    raw = subprocess.check_output(['/usr/bin/xwd', '-root', '-silent'], timeout=4,
                                  stderr=subprocess.DEVNULL)
    header = struct.unpack_from('>25I', raw)
    size, version, fmt, depth, width, height, offset, order = header[:8]
    bpp, stride, _, red, green, blue = header[11:17]
    start = size + 12 * header[19]
    if ((version, fmt, depth, width, height, offset, order, bpp, stride) !=
            (7, 2, 24, WIDTH, HEIGHT, 0, 0, 32, WIDTH * 4)
            or (red, green, blue) != (0xff0000, 0xff00, 0xff)
            or size < 100 or len(raw) != start + stride * height):
        raise RuntimeError('Unsupported virtual framebuffer format.')

    def chunk(kind, payload):
        return (struct.pack('>I', len(payload)) + kind + payload
                + struct.pack('>I', zlib.crc32(kind + payload)))

    working = bytearray()
    for row in range(height):
        pixels = raw[start + row * stride:start + (row + 1) * stride]
        scanline = bytearray(width * 3)
        scanline[0::3], scanline[1::3], scanline[2::3] = pixels[2::4], pixels[1::4], pixels[0::4]
        working.extend(b'\0')
        working.extend(scanline)
    png = (b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', width, height, 8, 2, 0, 0, 0))
           + chunk(b'IDAT', zlib.compress(working, 3)) + chunk(b'IEND', b''))
    return base64.b64encode(png).decode('ascii')


def stop(proc):
    if proc and proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=2)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=2)


def main():
    cpu_seconds, address_bytes, minimum_priority = map(int, sys.argv[2:5])
    if (resource.getrlimit(resource.RLIMIT_CPU) != (cpu_seconds, cpu_seconds + 1)
            or resource.getrlimit(resource.RLIMIT_AS) != (address_bytes, address_bytes)):
        raise RuntimeError('The Linux kernel did not apply the graphical process limits.')
    priority = os.getpriority(os.PRIO_PROCESS, 0)
    if priority < minimum_priority:
        raise RuntimeError('The Linux scheduler did not apply the reduced graphical priority.')
    if any(Path(path).exists() for path in ('/mnt', '/home', '/run/WSL', '/mnt/wslg', '/dev/dri')):
        raise RuntimeError('Unexpected host resources in the graphical namespace.')
    if len(Path('/proc/net/route').read_text().splitlines()) != 1:
        raise RuntimeError('Unexpected network routes in the graphical namespace.')
    document = '/input/document' + ('.blend' if sys.argv[1] == 'blender' else '')
    mounts = [line.split() for line in Path('/proc/mounts').read_text().splitlines()]
    if not any(parts[1] == document and 'ro' in parts[3].split(',') for parts in mounts):
        raise RuntimeError('The project document is not mounted read-only.')
    for program in ('Xvfb', 'xdotool', 'xwd'):
        if not os.access('/usr/bin/' + program, os.X_OK):
            raise RuntimeError(f'Install {program} in the isolated Linux distribution.')
    app = APPLICATIONS[sys.argv[1]]
    if not os.access(app[0], os.X_OK):
        raise RuntimeError(f'Install {Path(app[0]).name} in the isolated Linux distribution.')
    read_fd, write_fd = os.pipe()
    xserver = client = None
    try:
        try:
            xserver = subprocess.Popen(['/usr/bin/Xvfb', '-displayfd', str(write_fd), '-screen', '0',
                                       f'{WIDTH}x{HEIGHT}x24', '-nolisten', 'tcp'],
                                      pass_fds=(write_fd,), stdin=subprocess.DEVNULL,
                                      stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        finally:
            os.close(write_fd)
        try:
            if not select.select([read_fd], [], [], 7)[0]:
                raise RuntimeError('The private X11 display startup timed out.')
            display = os.read(read_fd, 64).strip()
            if not display.isdigit():
                detail = xserver.stderr.read(600).decode('utf-8', errors='replace').strip()
                raise RuntimeError('The private X11 display could not start. ' + detail)
        finally:
            os.close(read_fd)
        os.environ['DISPLAY'] = ':' + display.decode('ascii')
        client = subprocess.Popen(app, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                  stderr=subprocess.DEVNULL)
        deadline = monotonic() + 12
        while True:
            if client.poll() is not None or xserver.poll() is not None or monotonic() > deadline:
                raise RuntimeError('The graphical application could not open a window on its private display.')
            visible = subprocess.run(['/usr/bin/xdotool', 'search', '--onlyvisible', '--name', '.'],
                                     capture_output=True, timeout=3)
            if visible.returncode == 0 and visible.stdout.strip():
                window = visible.stdout.splitlines()[0].decode('ascii')
                subprocess.run(['/usr/bin/xdotool', 'windowfocus', window], check=True, timeout=3,
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                break
            sleep(.1)
        emit({'ready': True, 'width': WIDTH, 'height': HEIGHT, 'cpu_seconds': cpu_seconds,
              'address_mib': address_bytes // (1024 * 1024), 'priority': priority})
        while True:
            if client.poll() is not None:
                if client.returncode == -signal.SIGXCPU:
                    emit({'error': 'The application reached its configured CPU time limit.'})
                else:
                    emit({'closed': True})
                break
            if not select.select([sys.stdin], [], [], .2)[0]:
                continue
            line = sys.stdin.readline()
            if not line:
                break
            command = json.loads(line)
            operation = command.get('operation')
            if operation == 'screenshot':
                emit({'png': screenshot()})
                continue
            if operation == 'click':
                x, y = command.get('x'), command.get('y')
                if not (type(x) is type(y) is int and 0 <= x < WIDTH and 0 <= y < HEIGHT):
                    raise ValueError('Choose a point inside the worker preview.')
                args = ['mousemove', str(x), str(y), 'click', '1']
            elif operation == 'key' and command.get('key') in {'Return', 'Escape', 'Tab', 'Left', 'Right', 'Up', 'Down'}:
                args = ['key', command['key']]
            elif operation == 'type' and isinstance(command.get('text'), str) and (
                    len(command['text']) <= 1000 and command['text'].isascii() and command['text'].isprintable()):
                args = ['type', '--clearmodifiers', '--', command['text']]
            else:
                raise ValueError('Unsupported graphical worker input.')
            subprocess.run(['/usr/bin/xdotool', *args], check=True, timeout=4,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            emit({'input': True})
    finally:
        stop(client)
        stop(xserver)


if __name__ == '__main__':
    try:
        main()
    except (ValueError, OSError, RuntimeError, subprocess.SubprocessError) as exc:
        emit({'error': str(exc)[:240]})
        raise SystemExit(1)
