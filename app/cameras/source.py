"""FFmpeg input options and process helpers shared by the camera services."""
import json
import math
import os
import subprocess
import time
from urllib.parse import urlsplit, urlunsplit
from urllib.request import Request, urlopen

try:
    from . import control
    from .capture_settings import validate, DEFAULTS
    from .files import write_json
except ImportError:
    import control
    from capture_settings import validate, DEFAULTS
    from files import write_json

MAX_FRAME_BYTES = 16 * 1024 * 1024
# Common prefix of every FFmpeg command: no terminal input, no banner.
FFMPEG = ['ffmpeg', '-nostdin', '-hide_banner']
_CAPTURE_CACHE = None
_CAPTURE_CACHE_AT = 0
_CAPTURE_CAPABILITIES = None
_CAPTURE_CAPABILITIES_AT = 0


def stop_process(process, timeout=3, signal=None):
    """Stop a child: terminate (or send `signal`), wait, and kill it if it does not exit."""
    if process.poll() is not None:
        return
    if signal is None:
        process.terminate()
    else:
        process.send_signal(signal)
    try:
        process.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait()


def is_pi_stream(url):
    parsed = urlsplit(url)
    return parsed.scheme == 'http' and parsed.hostname == '127.0.0.1' and parsed.path == '/stream.ts'


def input_args(url):
    parsed = urlsplit(url)
    if parsed.scheme == 'rtsp' and parsed.hostname:
        return ['-rtsp_transport', 'tcp', '-timeout', '15000000', '-i', url]
    if is_pi_stream(url):
        return ['-rw_timeout', '15000000', '-i', url]
    raise ValueError('Use an RTSP camera URL or the loopback Pi camera /stream.ts endpoint')


def preview_input_args(url, transport='tcp', strict=True):
    """Return input options that favor the newest frame for live preview."""
    parsed = urlsplit(url)
    if parsed.scheme == 'rtsp' and parsed.hostname:
        if transport not in ('tcp', 'udp'):
            raise ValueError('Unsupported RTSP preview transport')
        args = [
            '-fflags', '+discardcorrupt+nobuffer',
            '-flags', 'low_delay',
        ]
        if os.environ.get('CAMERA_SPARSE_PREVIEW') == '1':
            args += ['-threads', '1']
        if strict:
            args += ['-err_detect', 'explode']
        return args + [
            '-analyzeduration', '0',
            '-probesize', '32768',
            '-max_delay', '0',
            '-reorder_queue_size', '0',
            '-rtsp_transport', transport,
            '-timeout', '3000000',
            '-i', url,
        ]
    # Probe briefly: the default five-second probe delays the first frame of the Pi
    # stream (measured 6-7 s at 3280x2464) past the preview watchdog, causing a restart loop.
    # Automatic H.264 frame threading buffers multiple source frames. At camera frame
    # rates this creates seconds of delay even when JPEGs arrive regularly afterward.
    return ['-fflags', '+discardcorrupt', '-flags', 'low_delay', '-threads', '1',
            '-err_detect', 'explode',
            '-analyzeduration', '0', '-probesize', '32768', *input_args(url)]


def browser_stream_url(url):
    """Return an optional RTSP substream URL without duplicating credentials."""
    path = os.environ.get('CAMERA_PREVIEW_PATH', '').strip()
    parsed = urlsplit(url)
    if not path or parsed.scheme != 'rtsp' or not parsed.hostname:
        return url
    if not path.startswith('/') or '?' in path or '#' in path:
        raise ValueError('CAMERA_PREVIEW_PATH must be an absolute URL path')
    return urlunsplit(parsed._replace(path=path, query='', fragment=''))


def capture_url():
    return os.environ.get('CAMERA_CAPTURE_URL', '').rstrip('/')


def analysis_stream_url():
    """Return the camera-encoded MJPEG analysis stream while it is enabled, else ''."""
    url = os.environ.get('CAMERA_ANALYSIS_URL', '')
    if not url or urlsplit(url).scheme != 'rtsp' or not capture_url():
        return ''
    return url if capture_settings().get('analysis_fps') else ''


def capture_settings():
    global _CAPTURE_CACHE, _CAPTURE_CACHE_AT
    if not capture_url():
        return dict(DEFAULTS)
    path = control.root() / 'capture.json'
    if path.exists():
        return validate(json.loads(path.read_text()))
    if _CAPTURE_CACHE is not None and time.monotonic()-_CAPTURE_CACHE_AT < 2:
        return dict(_CAPTURE_CACHE)
    try:
        with urlopen(capture_url() + '/api/config', timeout=2) as response:
            _CAPTURE_CACHE = validate(json.load(response))
    except OSError:
        _CAPTURE_CACHE = dict(DEFAULTS)
    _CAPTURE_CACHE_AT = time.monotonic()
    return dict(_CAPTURE_CACHE)


def capture_signature(settings=None):
    return json.dumps(capture_settings() if settings is None else settings, sort_keys=True)


def capture_capabilities():
    """Remote capture agents advertise their supported subset of the shared UI."""
    global _CAPTURE_CAPABILITIES, _CAPTURE_CAPABILITIES_AT
    if not capture_url() or urlsplit(capture_url()).hostname == '127.0.0.1':
        return None
    if _CAPTURE_CAPABILITIES is None or time.monotonic() - _CAPTURE_CAPABILITIES_AT > 60:
        with urlopen(capture_url() + '/api/capabilities', timeout=2) as response:
            _CAPTURE_CAPABILITIES = json.load(response)
        _CAPTURE_CAPABILITIES_AT = time.monotonic()
    return _CAPTURE_CAPABILITIES


def capture_live_sample():
    """Read optional live exposure and gain without changing the saved capture profile."""
    try:
        with urlopen(capture_url() + '/api/exposure', timeout=1) as response:
            sample = json.load(response)
    except (OSError, ValueError):
        return {}
    if not isinstance(sample, dict):
        return {}
    result = {}
    exposure, gain = sample.get('actual_exposure_us'), sample.get('actual_gain')
    if type(exposure) is int and exposure > 0:
        result['actual_exposure_us'] = exposure
    if type(gain) in (int, float) and 0 < gain < float('inf'):
        result['actual_gain'] = gain
    return result


def capture_node_health():
    """Read optional CPU, memory and temperature values of a camera node."""
    try:
        with urlopen(capture_url() + '/api/health', timeout=1) as response:
            sample = json.load(response)
    except (OSError, ValueError):
        return {}
    if not isinstance(sample, dict):
        return {}
    keys = ('cpu_percent', 'memory_used_mb', 'memory_total_mb', 'temperature_c')
    return {k: sample[k] for k in keys if type(sample.get(k)) in (int, float) and abs(sample[k]) < float('inf')}


def configure_capture(data):
    if not capture_url():
        raise ValueError('This camera has no capture-control endpoint')
    request = Request(capture_url() + '/api/config', data=json.dumps(data).encode(),
        headers={'Content-Type': 'application/json', 'X-Camera-Control': '1'}, method='POST')
    with urlopen(request, timeout=10) as response:
        settings = json.load(response)
    write_json(control.root() / 'capture.json', settings)
    return settings


def snapshot(after=None):
    request = Request(capture_url() + '/snapshot.jpg', headers={'X-Camera-After': after} if after else {})
    with urlopen(request, timeout=6) as response:
        jpeg = response.read(MAX_FRAME_BYTES + 1)
        captured_at = float(response.headers['X-Camera-Captured-At'])
        token = response.headers['X-Camera-Sequence']
    maximum_age = max(1, capture_settings()['snapshot_interval_ms']/500)
    if (not token or not math.isfinite(captured_at) or not -.5 <= time.time()-captured_at <= maximum_age
            or len(jpeg) > MAX_FRAME_BYTES or not jpeg.startswith(b'\xff\xd8') or not jpeg.endswith(b'\xff\xd9')):
        raise ValueError('Snapshot is incomplete or stale')
    return jpeg, captured_at, token
