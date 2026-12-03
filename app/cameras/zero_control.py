"""Small, IP-restricted capture-control API for a native Zero camera publisher."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import ipaddress
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import threading

try:
    from .capture_settings import (ANALYSIS_FPS, ANALYSIS_PATH, ANALYSIS_RESOLUTIONS, AWB_MODES, DEFAULTS,
                                   DEFAULT_ANALYSIS_QUALITY, analysis_dimensions, validate_update)
except ImportError:
    from capture_settings import (ANALYSIS_FPS, ANALYSIS_PATH, ANALYSIS_RESOLUTIONS, AWB_MODES, DEFAULTS,
                                  DEFAULT_ANALYSIS_QUALITY, analysis_dimensions, validate_update)

RESOLUTIONS = tuple(ANALYSIS_RESOLUTIONS.values())
# MediaMTX refuses an MJPEG height that is not a multiple of 8 and then exits cleanly,
# which leaves the node without RTSP until someone restarts it.
assert all(height % 8 == 0 for _, height in RESOLUTIONS)
# Fixed exposure freezes moving subjects; 0 keeps automatic exposure.
SHUTTERS = (0, 200, 500, 1000, 2000, 4000, 8000)
# Fixed analogue gain; 0 lets automatic exposure choose it.
GAINS = (0, 1, 1.5, 2, 3, 4, 6, 8, 12, 16)
BITRATES = (2000000, 4000000, 6000000, 8000000)
IMX415_MODE = '3864:2192:10:P'
CAPABILITIES = dict(device='bms-zero-camera', capture_modes=['video'], resolutions=list(ANALYSIS_RESOLUTIONS),
                    fps=[5, 10, 15], rotations=[0, 180], shutters=list(SHUTTERS), bitrates=list(BITRATES),
                    analysis_fps=list(ANALYSIS_FPS), analysis_path='/' + ANALYSIS_PATH,
                    analysis_resolutions=['main', *ANALYSIS_RESOLUTIONS], analysis_qualities=[50, 60, 75, 85],
                    gains=list(GAINS), awb_modes=list(AWB_MODES), live_health=True,
                    note='Zero camera: video up to 1920 × 1080. Exposure and gain are automatic or fixed; a short '
                         'fixed exposure freezes moving material and needs bright, flicker-free light. A fixed gain '
                         'and white balance keep a uniform scene steady between frames. The analysis stream uses camera-encoded MJPEG at a selectable resolution, '
                         'frame rate and JPEG quality. It replaces central H.264 decoding for detection and live preview, '
                         'while event video keeps the main H.264 stream. '
                         'The 16:9 view is preserved when changing resolution. '
                         'Rotate 180° corrects a camera mounted upside down. '
                         'Applying settings pauses detection and event recording. '
                         'After changing capture settings, check the image and learn a new normal view.')


def exposure_sensor():
    if not shutil.which('v4l2-ctl'):
        return None
    for sensor in Path('/sys/class/video4linux').glob('v4l-subdev*'):
        try:
            if (sensor / 'name').read_text().strip().partition(' ')[0] == 'imx415':
                return sensor
        except OSError:
            continue
    return None


class NodeHealth:
    """CPU load, memory use and chip temperature of this node; unreadable values are omitted."""
    def __init__(self, proc='/proc', thermal='/sys/class/thermal/thermal_zone0/temp'):
        self.proc, self.thermal = Path(proc), Path(thermal)
        self.lock = threading.Lock()
        self.previous = self.cpu_times()

    def cpu_times(self):
        """Return (busy, total) jiffies of all cores since boot, or None."""
        try:
            # user nice system idle iowait irq softirq steal; guest time is already in user.
            values = [int(v) for v in (self.proc / 'stat').read_text().split('\n', 1)[0].split()[1:9]]
            return sum(values) - values[3] - values[4], sum(values)
        except (OSError, ValueError, IndexError):
            return None

    def sample(self):
        result = {}
        with self.lock:
            # The load is averaged since the previous request.
            current = self.cpu_times()
            if current and self.previous and current[1] > self.previous[1]:
                load = 100 * (current[0] - self.previous[0]) / (current[1] - self.previous[1])
                result['cpu_percent'] = round(min(100, max(0, load)), 1)
            self.previous = current
        try:
            memory = dict(line.split(':', 1) for line in (self.proc / 'meminfo').read_text().splitlines())
            total, available = (int(memory[k].split()[0]) for k in ('MemTotal', 'MemAvailable'))
            result.update(memory_used_mb=round((total - available) / 1024), memory_total_mb=round(total / 1024))
        except (OSError, ValueError, KeyError, IndexError):
            pass
        try:
            result['temperature_c'] = round(int(self.thermal.read_text()) / 1000, 1)
        except (OSError, ValueError):
            pass
        return result


class CaptureControl:
    def __init__(self, path):
        self.path = Path(path)
        self.lock = threading.RLock()

    def config(self):
        return json.loads(self.path.read_text())

    def allowed(self, address):
        peer = ipaddress.ip_address(address)
        return any(peer in ipaddress.ip_network(network) for user in self.config()['authInternalUsers']
                   if user['user'] == 'any' and any(p['action'] == 'read' for p in user['permissions'])
                   for network in user['ips'])

    def settings(self):
        with self.lock:
            paths = self.config()['paths']
            camera = paths['cam']
            analysis = paths.get(ANALYSIS_PATH)
            width, height = camera['rpiCameraWidth'], camera['rpiCameraHeight']
            settings = dict(DEFAULTS, width=width, height=height,
                            fps=camera['rpiCameraFPS'], bitrate=camera['rpiCameraBitrate'],
                            shutter_us=int(camera.get('rpiCameraShutter', 0)),
                            gain=camera.get('rpiCameraGain', 0), awb=camera.get('rpiCameraAWB', 'auto'),
                            analysis_fps=int(analysis['rpiCameraFPS']) if analysis else 0,
                            rotation=180 if camera.get('rpiCameraHFlip') and camera.get('rpiCameraVFlip') else 0)
            if analysis:
                dimensions = analysis['rpiCameraWidth'], analysis['rpiCameraHeight']
                if dimensions != (width, height):
                    settings['analysis_resolution'] = f'{dimensions[0]}x{dimensions[1]}'
                settings['analysis_quality'] = int(analysis.get('rpiCameraMJPEGQuality', DEFAULT_ANALYSIS_QUALITY))
            return settings

    def live_sample(self):
        """Read the current sensor values of the settings that are on Auto."""
        result = dict(actual_exposure_us=None, actual_gain=None)
        sensor = exposure_sensor()
        if sensor is None:
            return result
        settings = self.settings()
        if settings['shutter_us'] and settings['gain']:
            return result
        power_state = sensor / 'device/power/runtime_status'
        try:
            if power_state.read_text().strip() != 'active':
                return result
            sample = subprocess.run(
                ['v4l2-ctl', '-d', '/dev/' + sensor.name, '--get-subdev-fmt', 'pad=0',
                 '--get-ctrl', 'exposure,analogue_gain,horizontal_blanking,pixel_rate'],
                capture_output=True, text=True, check=True, timeout=0.5).stdout
            controls = {}
            for line in sample.splitlines():
                name, _, value = line.partition(':')
                controls[name.strip()] = value.strip()
            width = int(controls['Width/Height'].split('/')[0])
            blanking = int(controls['horizontal_blanking'])
            pixel_rate = int(controls['pixel_rate'])
            lines = int(controls['exposure'])
            gain_steps = int(controls['analogue_gain'])
            if min(width, pixel_rate, lines) > 0 and min(blanking, gain_steps) >= 0 \
                    and power_state.read_text().strip() == 'active':
                if not settings['shutter_us']:
                    # The IMX415 exposure control is in sensor lines, each including horizontal blanking.
                    result['actual_exposure_us'] = round(lines * (width + blanking) * 1_000_000 / pixel_rate)
                if not settings['gain']:
                    # The IMX415 analogue gain control counts 0.3 dB steps.
                    result['actual_gain'] = round(10 ** (gain_steps * 0.3 / 20), 2)
        except (OSError, subprocess.SubprocessError, KeyError, ValueError):
            pass
        return result

    def update(self, body):
        with self.lock:
            current = self.settings()
            settings = validate_update(current, body)
            dimensions = settings['width'], settings['height']
            if (dimensions not in RESOLUTIONS or settings['fps'] not in CAPABILITIES['fps']
                    or settings['capture_mode'] != 'video'
                    or settings['snapshot_interval_ms'] != DEFAULTS['snapshot_interval_ms']):
                raise ValueError('Select video at 640x360, 1280x720 or 1920x1080 and 5, 10 or 15 FPS')
            # A hand-edited bitrate outside the list stays valid until it is changed.
            if (settings['shutter_us'] not in SHUTTERS or settings['gain'] not in GAINS
                    or settings['bitrate'] not in (*BITRATES, current['bitrate'])):
                raise ValueError('Select a supported exposure, gain and bitrate')
            config = self.config()
            camera = config['paths']['cam']
            mode = camera.get('rpiCameraMode')
            if mode != IMX415_MODE:
                mode = '2592:1944:10:P' if settings['width'] > 1296 else '1296:972:10:P'
            camera.update(rpiCameraWidth=settings['width'], rpiCameraHeight=settings['height'],
                          rpiCameraFPS=settings['fps'], rpiCameraIDRPeriod=int(settings['fps']),
                          rpiCameraMode=mode, rpiCameraBitrate=settings['bitrate'],
                          rpiCameraShutter=settings['shutter_us'], rpiCameraGain=float(settings['gain']),
                          rpiCameraAWB=settings['awb'])
            # Both flips are a 180-degree rotation relative to the libcamera default,
            # which already compensates the device-tree mounting rotation.
            flipped = settings['rotation'] == 180
            camera.update(rpiCameraHFlip=flipped, rpiCameraVFlip=flipped)
            self.apply_analysis_stream(config, settings)
            # The publisher watches this file and reloads the camera path automatically.
            # Rename within the same directory prevents partial configurations.
            with tempfile.NamedTemporaryFile(mode='w', dir=self.path.parent, delete=False) as stream:
                temporary = Path(stream.name)
                try:
                    json.dump(config, stream, indent=2)
                    stream.flush()
                    os.fsync(stream.fileno())
                    temporary.replace(self.path)
                finally:
                    temporary.unlink(missing_ok=True)
            return settings

    @staticmethod
    def apply_analysis_stream(config, settings):
        """Add or remove the secondary MJPEG path and its read permission.

        The software JPEG encoder runs whenever the main stream runs, even without an
        analysis reader, so the path exists only while the stream is enabled.
        """
        permission = dict(action='read', path=ANALYSIS_PATH)
        readers = [user for user in config['authInternalUsers'] if user['user'] == 'any'
                   and any(p == dict(action='read', path='cam') for p in user['permissions'])]
        for user in readers:
            user['permissions'] = [p for p in user['permissions'] if p != permission]
        if not settings['analysis_fps']:
            config['paths'].pop(ANALYSIS_PATH, None)
            return
        width, height = analysis_dimensions(settings)
        config['paths'][ANALYSIS_PATH] = dict(
            source='rpiCamera', sourceOnDemand=True, sourceOnDemandStartTimeout='20s',
            sourceOnDemandCloseAfter='5s', rpiCameraSecondary=True,
            rpiCameraWidth=width, rpiCameraHeight=height,
            rpiCameraFPS=settings['analysis_fps'], rpiCameraCodec='mjpeg',
            rpiCameraMJPEGQuality=settings['analysis_quality'])
        for user in readers:
            user['permissions'].append(permission)


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def send(self, body, code=200):
        data = json.dumps(body).encode()
        self.send_response(code)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(data)))
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        self.wfile.write(data)

    def dispatch(self):
        try:
            if not self.server.control.allowed(self.client_address[0]):
                return self.send(dict(error='Capture control is restricted to the central host'), 403)
            if self.command == 'GET' and self.path == '/api/capabilities':
                capabilities = dict(CAPABILITIES, live_exposure=True) if exposure_sensor() else CAPABILITIES
                return self.send(capabilities)
            if self.command == 'GET' and self.path == '/api/exposure':
                return self.send(self.server.control.live_sample())
            if self.command == 'GET' and self.path == '/api/health':
                return self.send(self.server.health.sample())
            if self.path != '/api/config':
                return self.send(dict(error='Unknown route'), 404)
            if self.command == 'GET':
                return self.send(self.server.control.settings())
            if self.headers.get('X-Camera-Control') != '1':
                return self.send(dict(error='Camera control header required'), 403)
            size = int(self.headers.get('Content-Length', '0'))
            if not 1 <= size <= 2048:
                raise ValueError('Invalid request size')
            return self.send(self.server.control.update(json.loads(self.rfile.read(size))))
        except (ValueError, TypeError) as error:
            self.send(dict(error=str(error)), 400)
        except OSError:
            self.send(dict(error='Camera configuration is unavailable'), 503)

    do_GET = do_POST = dispatch


def main():
    server = ThreadingHTTPServer(('0.0.0.0', 8084), Handler)
    server.control = CaptureControl(os.environ.get('BMS_ZERO_CONFIG', '/var/lib/bms-zero-camera/mediamtx.json'))
    server.health = NodeHealth()
    server.serve_forever()


if __name__ == '__main__':
    main()
