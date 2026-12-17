"""Trusted command loop for a single program in a private X11 namespace."""
import base64
import json
import os
from pathlib import Path
import resource
import select
import signal
import stat
import struct
import subprocess
import sys
from tempfile import TemporaryFile
from time import monotonic, sleep
import zlib


WIDTH, HEIGHT = 800, 600
APPLICATIONS = {
    'text': ('/usr/bin/xmessage', '-file', '/input/document', '-buttons', 'Close:0',
             '-default', 'Close', '-geometry', '760x500+8+8'),
    'blender': ('/usr/bin/blender', '--factory-startup', '--disable-autoexec', '-noaudio', '--threads', '2',
                '--window-border', '--window-geometry', '8', '8', '784', '584',
                '/input/document.blend'),
}
BLENDER_RENDER = """import bpy
s = bpy.context.scene
if s.camera is None:
    raise RuntimeError('The scene has no active camera. Add one before rendering a still preview.')
s.render.engine = 'CYCLES'
s.cycles.device = 'CPU'
s.cycles.samples = 4
s.cycles.use_denoising = False
s.render.resolution_percentage = 100
s.render.resolution_x = 320
s.render.resolution_y = 240
s.render.image_settings.file_format = 'PNG'
s.render.filepath = '/tmp/portfolio-preview.png'
bpy.ops.render.render(write_still=True)
"""


def emit(value):
    print(json.dumps(value, separators=(',', ':')), flush=True)


def export_file(kind, directory='/tmp'):
    names = {'blend': 'portfolio-output.blend', 'png': 'portfolio-preview.png'}
    if kind not in names:
        raise ValueError('Choose a supported graphical output.')
    path = Path(directory) / names[kind]
    try:
        descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
        with os.fdopen(descriptor, 'rb') as source:
            before = os.fstat(source.fileno())
            if not stat.S_ISREG(before.st_mode) or before.st_nlink != 1 or not 0 < before.st_size <= 16 * 1024 * 1024:
                raise ValueError('The graphical output is missing, linked, empty, or too large.')
            data = source.read(16 * 1024 * 1024 + 1)
            after = os.fstat(source.fileno())
            if len(data) != before.st_size or (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
                raise ValueError('The graphical output changed while it was read.')
    except OSError as error:
        raise ValueError('The requested graphical output is unavailable.') from error
    if kind == 'png' and not data.startswith(b'\x89PNG\r\n\x1a\n'):
        raise ValueError('The rendered output is not a PNG.')
    return base64.b64encode(data).decode('ascii')


def screen_pixels():
    raw = subprocess.check_output(['/usr/bin/xwd', '-root', '-silent'], timeout=4,
                                  stderr=subprocess.DEVNULL)
    if len(raw) < 100:
        raise RuntimeError('The private display returned an incomplete framebuffer.')
    header = struct.unpack_from('>25I', raw)
    size, version, fmt, depth, width, height, offset, order = header[:8]
    bpp, stride, _, red, green, blue = header[11:17]
    start = size + 12 * header[19]
    if ((version, fmt, depth, width, height, offset, order, stride) !=
            (7, 2, 24, WIDTH, HEIGHT, 0, 0, WIDTH * 4) or bpp not in {24, 32}
            or (red, green, blue) != (0xff0000, 0xff00, 0xff)
            or size < 100 or len(raw) != start + stride * height):
        raise RuntimeError(f'Unsupported virtual framebuffer format ({width}×{height}, depth {depth}, '
                           f'{bpp} bits/pixel, stride {stride}, {len(raw) - start} image bytes).')
    return raw[start:], bpp // 8


def screenshot():
    data, channels = screen_pixels()
    stride = WIDTH * 4

    def chunk(kind, payload):
        return (struct.pack('>I', len(payload)) + kind + payload
                + struct.pack('>I', zlib.crc32(kind + payload)))

    working = bytearray()
    for row in range(HEIGHT):
        pixels = data[row * stride:row * stride + WIDTH * channels]
        scanline = bytearray(WIDTH * 3)
        scanline[0::3] = pixels[2::channels]
        scanline[1::3] = pixels[1::channels]
        scanline[2::3] = pixels[0::channels]
        working.extend(b'\0')
        working.extend(scanline)
    png = (b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', WIDTH, HEIGHT, 8, 2, 0, 0, 0))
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


def log_tail(log):
    length = os.fstat(log.fileno()).st_size
    return os.pread(log.fileno(), 440, max(0, length - 440)).decode('utf-8', errors='replace').strip()


def render_blender(resources):
    with TemporaryFile() as log:
        process = subprocess.Popen(['/usr/bin/blender', '--background', '--factory-startup', '--disable-autoexec',
                                 '-noaudio', '--threads', '2', '/input/document.blend',
                                 '--python-exit-code', '1', '--python-expr', BLENDER_RENDER],
                                stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT)
        try:
            deadline = monotonic() + 65
            while process.poll() is None:
                if monotonic() >= deadline:
                    raise RuntimeError('Blender exceeded the preview render time limit.')
                if select.select([sys.stdin], [], [], .15)[0] and not sys.stdin.readline():
                    return
        finally:
            stop(process)
        output = Path('/tmp/portfolio-preview.png')
        if process.returncode or not output.is_file() or output.stat().st_size > 4 * 1024 * 1024:
            raise RuntimeError('Blender could not render this scene. ' + log_tail(log))
        image = output.read_bytes()
    if not image.startswith(b'\x89PNG\r\n\x1a\n'):
        raise RuntimeError('Blender returned an invalid preview.')
    emit({'ready': True, 'read_only': True, 'width': 320, 'height': 240, **resources})
    frame = base64.b64encode(image).decode('ascii')
    for line in sys.stdin:
        command = json.loads(line)
        if command.get('operation') == 'export' and command.get('format') == 'png':
            try:
                emit({'artifact': export_file('png')})
            except ValueError as error:
                emit({'artifact_error': str(error)})
        elif command.get('operation') == 'screenshot':
            emit({'png': frame})
        else:
            raise ValueError('This worker shows a rendered preview.')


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
    application = sys.argv[1]
    document = '/input/document' + ('.blend' if application.startswith('blender') else '')
    mounts = [line.split() for line in Path('/proc/mounts').read_text().splitlines()]
    if not any(parts[1] == document and 'ro' in parts[3].split(',') for parts in mounts):
        raise RuntimeError('The project document is not mounted read-only.')
    limits = {'cpu_seconds': cpu_seconds, 'address_mib': address_bytes // (1024 * 1024), 'priority': priority}
    if application == 'blender_render':
        if not os.access('/usr/bin/blender', os.X_OK):
            raise RuntimeError('Install Blender in the isolated Linux distribution.')
        render_blender(limits)
        return
    for program in ('Xvfb', 'xdotool', 'xwd'):
        if not os.access('/usr/bin/' + program, os.X_OK):
            raise RuntimeError(f'Install {program} in the isolated Linux distribution.')
    app = APPLICATIONS[application]
    if not os.access(app[0], os.X_OK):
        raise RuntimeError(f'Install {Path(app[0]).name} in the isolated Linux distribution.')
    read_fd, write_fd = os.pipe()
    xserver = client = None
    app_log = TemporaryFile()
    try:
        try:
            server = ['/usr/bin/Xvfb', '-screen', '0', f'{WIDTH}x{HEIGHT}x24']
            xserver = subprocess.Popen([*server, '-displayfd', str(write_fd), '-nolisten', 'tcp'],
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
        if any(len(Path(f'/proc/net/{family}').read_text().splitlines()) > 1 for family in ('tcp', 'tcp6')):
            raise RuntimeError('The graphical display opened an unexpected TCP socket.')
        client = subprocess.Popen(app, stdin=subprocess.DEVNULL, stdout=app_log, stderr=subprocess.STDOUT)
        # Software rendering can take longer on a cold WSL display.
        deadline = monotonic() + (40 if application == 'blender' else 12)
        while True:
            if client.poll() is not None or xserver.poll() is not None or monotonic() > deadline:
                reason = (f'application exited ({client.returncode})' if client.returncode is not None else
                          f'display exited ({xserver.returncode})' if xserver.returncode is not None else 'startup timed out')
                raise RuntimeError(f'The graphical application did not draw its private display ({reason}). ' + log_tail(app_log))
            window_name = 'document.*Blender' if application == 'blender' else '.'
            visible = subprocess.run(['/usr/bin/xdotool', 'search', '--onlyvisible', '--name', window_name],
                                     capture_output=True, timeout=3)
            if visible.returncode == 0 and visible.stdout.strip():
                window = visible.stdout.splitlines()[0].decode('ascii')
                subprocess.run(['/usr/bin/xdotool', 'windowfocus', window], check=True, timeout=3,
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                if application == 'blender':
                    pixels, channels = screen_pixels()
                    stride = WIDTH * 4
                    points = (y * stride + x * channels for y in range(80, 520, 16) for x in range(80, 720, 16))
                    base = 80 * stride + 80 * channels
                    if all(pixels[index:index + 3] == pixels[base:base + 3] for index in points):
                        sleep(.2)
                        continue
                title = subprocess.check_output(['/usr/bin/xdotool', 'getwindowname', window], timeout=3,
                                                stderr=subprocess.DEVNULL).decode('utf-8', errors='replace').strip()
                break
            sleep(.1)
        emit({'ready': True, 'width': WIDTH, 'height': HEIGHT, 'title': title[:200], **limits})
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
            if operation == 'export' and application == 'blender' and command.get('format') == 'blend':
                try:
                    emit({'artifact': export_file('blend')})
                except ValueError as error:
                    emit({'artifact_error': str(error)})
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
        try:
            stop(client)
            stop(xserver)
        finally:
            app_log.close()


if __name__ == '__main__':
    try:
        main()
    except (ValueError, OSError, RuntimeError, subprocess.SubprocessError) as exc:
        emit({'error': str(exc)[:240]})
        raise SystemExit(1)
