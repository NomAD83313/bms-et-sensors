"""Share one rpicam MPEG-TS encoder between local camera consumers."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import logging
import math
import os
from pathlib import Path
import queue
import signal
import subprocess
import threading
import time
import uuid

try:
    from .capture_settings import validate, validate_update, DEFAULTS
except ImportError:
    from capture_settings import validate, validate_update, DEFAULTS

LOG = logging.getLogger('pi-camera')


SETTINGS = Path(os.environ.get('PI_CAMERA_SETTINGS_FILE', '/var/lib/bms-pi-camera/config.json'))


def sensor_mode():
    """Full sensor readout, independent of output size (Sony IMX415 by default)."""
    return os.environ.get('PI_CAMERA_SENSOR_MODE', '3864:2192:10:P')


# A sensor whose aspect ratio is this close to the output's is cropped to it instead of
# padded: IMX415 (1.763) loses 0.8 % of its height for 16:9, avoiding a second encoder.
MAX_ASPECT_CROP = .02
_UNSUPPORTED_REPORTED = None


def geometry(settings):
    """Return (width, height, roi): the camera output size and the sensor area it shows.

    A near-matching sensor is centre-cropped to the output aspect ratio. Otherwise the
    full sensor image is fitted inside the output (even YUV420 sizes) and padded later.
    """
    sensor_width, sensor_height = map(int, sensor_mode().split(':')[:2])
    width, height = settings['width'], settings['height']
    ratio = (width / height) / (sensor_width / sensor_height)
    if 1 <= ratio <= 1 + MAX_ASPECT_CROP:
        crop = 1 / ratio
        return width, height, f'0,{(1 - crop) / 2:.6f},1,{crop:.6f}'
    if 1 - MAX_ASPECT_CROP <= ratio < 1:
        return width, height, f'{(1 - ratio) / 2:.6f},0,{ratio:.6f},1'
    scale = min(width / sensor_width, height / sensor_height)
    return (max(2, 2 * round(sensor_width * scale / 2)),
            max(2, 2 * round(sensor_height * scale / 2)), '0,0,1,1')


def image_size(settings):
    """Camera output size before padding."""
    return geometry(settings)[:2]


def mode():
    """Saved capture settings plus the optional runtime override (which must be valid)."""
    data = json.loads(SETTINGS.read_text()) if SETTINGS.exists() else {}
    try:
        data = validate(data)
    except ValueError:
        # Settings saved for another sensor (for example IMX219 4:3 sizes) must not stop capture.
        # mode() runs for every snapshot request: report this once per file content.
        global _UNSUPPORTED_REPORTED
        if _UNSUPPORTED_REPORTED != data:
            LOG.warning('Saved capture settings are not supported by this camera; using defaults')
            _UNSUPPORTED_REPORTED = data
        data = validate({})
    override = Path(os.environ.get('PI_CAMERA_MODE_FILE', '/run/bms-pi-camera-mode.json'))
    if override.exists():
        data.update(json.loads(override.read_text()))
    return validate(data)


def frame_rate(settings):
    if settings['capture_mode'] == 'snapshots':
        return 1000 / settings['snapshot_interval_ms']
    return settings['fps']


def command(settings=None):
    settings = mode() if settings is None else settings
    snapshots = settings['capture_mode'] == 'snapshots'
    fps = frame_rate(settings)
    width, height, roi = geometry(settings)
    padded = (width, height) != (settings['width'], settings['height'])
    args = ['rpicam-vid', '--nopreview', '--timeout', '0',
            '--mode', sensor_mode(), '--roi', roi,
            '--width', str(width), '--height', str(height),
            '--framerate', str(float(fps))]
    if settings['shutter_us']:
        args += ['--shutter', str(settings['shutter_us'])]
    if settings.get('rotation'):
        args += ['--rotation', str(settings['rotation'])]
    if padded:
        # Libav packs the ISP's padded rows and carries dimensions/timestamps.
        # Bare --codec yuv420 exposes hardware stride, corrupting narrow frames.
        args += ['--codec', 'libav', '--libav-video-codec', 'rawvideo',
                 '--libav-format', 'nut']
    elif snapshots:
        args += ['--codec', 'mjpeg', '--quality', '85']
    else:
        args += ['--codec', 'libav', '--low-latency', '--libav-video-codec', 'libx264',
                 '--libav-video-codec-opts',
                 'preset=ultrafast;tune=zerolatency;g=' + str(math.ceil(fps)),
                 '--libav-format', 'mpegts', '--bitrate', str(settings['bitrate'])]
    return args + ['--output', '-']


def padding_command(settings):
    width, height = image_size(settings)
    if (width, height) == (settings['width'], settings['height']):
        return None
    snapshots = settings['capture_mode'] == 'snapshots'
    fps = frame_rate(settings)
    args = ['ffmpeg', '-hide_banner', '-loglevel', 'warning', '-nostdin',
            '-f', 'nut', '-probesize', '32768', '-analyzeduration', '0',
            '-i', 'pipe:0', '-an', '-filter_threads', '1', '-vf',
            f"pad={settings['width']}:{settings['height']}:(ow-iw)/2:(oh-ih)/2:black,setsar=1",
            '-threads', '2']
    if snapshots:
        args += ['-c:v', 'mjpeg', '-q:v', '3', '-f', 'image2pipe']
    else:
        args += ['-c:v', 'libx264', '-preset', 'ultrafast', '-tune', 'zerolatency',
                 '-g', str(math.ceil(fps)), '-b:v', str(settings['bitrate']),
                 '-pix_fmt', 'yuv420p', '-f', 'mpegts', '-muxdelay', '0']
    return args + ['pipe:1']


class Broadcast:
    def __init__(self):
        self.lock = threading.Lock()
        self.clients = set()
        self.stop = threading.Event()
        self.reload = threading.Event()
        self.frame_condition = threading.Condition()
        self.frame = None
        self.frame_at = 0
        self.sequence = 0
        self.generation = uuid.uuid4().hex
        self.last_snapshot_request = float('-inf')

    def subscribe(self):
        with self.lock:
            if len(self.clients) >= 8:
                return None
            client = queue.Queue(maxsize=64)
            self.clients.add(client)
            return client

    def remove(self, client):
        with self.lock:
            self.clients.discard(client)

    def publish(self, chunk):
        with self.lock:
            for client in list(self.clients):
                try:
                    client.put_nowait(chunk)
                except queue.Full:
                    # Disconnect slow readers instead of dropping transport packets.
                    self.clients.remove(client)
                    while not client.empty():
                        client.get_nowait()
                    client.put_nowait(None)

    def has_clients(self):
        with self.lock:
            return bool(self.clients) or time.monotonic() - self.last_snapshot_request < 5

    def snapshot(self, after=None):
        with self.lock:
            self.last_snapshot_request = time.monotonic()
        deadline = time.monotonic() + 5
        with self.frame_condition:
            while self.frame is None or self.generation + '-' + str(self.sequence) == after or time.time() - self.frame_at > max(.5, mode()['snapshot_interval_ms'] / 500):
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return None
                self.frame_condition.wait(remaining)
            return self.frame, self.frame_at, self.generation + '-' + str(self.sequence)

    def reconfigure(self, settings):
        SETTINGS.parent.mkdir(parents=True, exist_ok=True)
        temporary = SETTINGS.with_name('config.' + uuid.uuid4().hex + '.tmp')
        temporary.write_text(json.dumps(settings))
        temporary.replace(SETTINGS)
        with self.frame_condition:
            self.frame, self.frame_at = None, 0
            self.generation = uuid.uuid4().hex
        self.reload.set()

    def run(self):
        while not self.stop.is_set():
            if not self.has_clients():
                self.stop.wait(.25)
                continue
            process = encoder = None
            buffer = b''
            self.reload.clear()
            try:
                settings = mode()
                process = subprocess.Popen(command(settings), stdout=subprocess.PIPE)
                pad = padding_command(settings)
                if pad:
                    encoder = subprocess.Popen(pad, stdin=process.stdout, stdout=subprocess.PIPE)
                    process.stdout.close()
                output = encoder if encoder is not None else process
                snapshots = settings['capture_mode'] == 'snapshots'
                generation = self.generation
                while not self.stop.is_set() and not self.reload.is_set() and self.has_clients():
                    chunk = output.stdout.read1(188 * 64)
                    if not chunk or self.reload.is_set():
                        break
                    self.publish(chunk)
                    if snapshots:
                        buffer += chunk
                        while True:
                            start = buffer.find(b'\xff\xd8')
                            end = buffer.find(b'\xff\xd9', max(0, start))
                            if start < 0 or end < 0:
                                break
                            with self.frame_condition:
                                if generation != self.generation or self.reload.is_set():
                                    break
                                self.frame = buffer[start:end+2]
                                self.frame_at = time.time()
                                self.sequence += 1
                                self.frame_condition.notify_all()
                            buffer = buffer[end+2:]
                        if len(buffer) > 16*1024*1024:
                            buffer = b''
            except (OSError, ValueError):
                LOG.exception('Cannot start rpicam-vid')
            finally:
                for child in (process, encoder):
                    if child is None:
                        continue
                    child.terminate()
                    try:
                        child.wait(timeout=3)
                    except subprocess.TimeoutExpired:
                        child.kill()
                        child.wait()
                    child.stdout.close()
                self.publish(None)
            if not self.stop.is_set() and not self.reload.is_set() and self.has_clients():
                LOG.warning('Camera stream interrupted; retrying in 3 seconds')
                self.stop.wait(3)


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def send(self, body, content_type, code=200, headers=None):
        self.send_response(code)
        self.send_header('Content-Type', content_type)
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        for key, value in (headers or {}).items():
            self.send_header(key, str(value))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        if self.path != '/api/config' or self.headers.get('X-Camera-Control') != '1':
            self.send_error(403)
            return
        try:
            length = int(self.headers.get('Content-Length', '0'))
            if not 0 < length <= 2048:
                raise ValueError('Invalid request size')
            data = json.loads(self.rfile.read(length))
            settings = validate_update(mode(), data)
            if settings['analysis_fps']:
                raise ValueError('The local Pi camera has no separate analysis stream')
            if settings['gain'] or settings['awb'] != 'auto':
                raise ValueError('The local Pi camera keeps automatic gain and white balance')
            self.server.broadcast.reconfigure(settings)
            self.send(json.dumps(settings).encode(), 'application/json')
        except (ValueError, TypeError) as error:
            self.send(str(error).encode(), 'text/plain', 400)
        except OSError:
            self.send(b'Cannot persist capture settings', 'text/plain', 503)

    def do_GET(self):
        if self.path == '/api/config':
            self.send(json.dumps(mode()).encode(), 'application/json')
            return
        if self.path == '/snapshot.jpg':
            if mode()['capture_mode'] != 'snapshots':
                self.send_error(409)
                return
            frame = self.server.broadcast.snapshot(self.headers.get('X-Camera-After'))
            if frame is None:
                self.send_error(503)
                return
            jpeg, captured_at, token = frame
            self.send(jpeg, 'image/jpeg', headers={'X-Camera-Captured-At': captured_at,
                      'X-Camera-Sequence': token})
            return
        if self.path != '/stream.ts':
            self.send_error(404)
            return
        client = self.server.broadcast.subscribe()
        if client is None:
            self.send_error(503)
            return
        self.connection.settimeout(10)
        try:
            self.send_response(200)
            self.send_header('Content-Type', 'video/mp2t')
            self.send_header('Cache-Control', 'no-store')
            self.end_headers()
            while not self.server.broadcast.stop.is_set():
                try:
                    chunk = client.get(timeout=10)
                except queue.Empty:
                    break
                if chunk is None:
                    break
                self.wfile.write(chunk)
        except (OSError, TimeoutError):
            pass
        finally:
            self.server.broadcast.remove(client)


def main():
    logging.basicConfig(level=logging.INFO)
    broadcast = Broadcast()
    server = ThreadingHTTPServer(('127.0.0.1', 8084), Handler)
    server.broadcast = broadcast
    worker = threading.Thread(target=broadcast.run, daemon=True)
    worker.start()

    def shutdown(*_):
        broadcast.stop.set()
        threading.Thread(target=server.shutdown, daemon=True).start()

    signal.signal(signal.SIGTERM, shutdown)
    signal.signal(signal.SIGINT, shutdown)
    try:
        server.serve_forever()
    finally:
        broadcast.stop.set()
        server.server_close()


if __name__ == '__main__':
    main()
