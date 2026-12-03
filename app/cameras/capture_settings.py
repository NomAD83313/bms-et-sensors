"""Validated capture profiles shared by the Pi host and camera application."""
import math

DEFAULT_ANALYSIS_QUALITY = 75
DEFAULTS = dict(capture_mode='video', width=1280, height=720, fps=15,
                bitrate=2000000, snapshot_interval_ms=200, shutter_us=0, rotation=0, analysis_fps=0,
                analysis_resolution='main', analysis_quality=DEFAULT_ANALYSIS_QUALITY, gain=0, awb='auto')
INTERVALS = (100, 200, 500, 1000)
# Optional camera-encoded MJPEG analysis stream (0 = off).
ANALYSIS_FPS = (0, 1, 2, 3, 4, 5)
ANALYSIS_RESOLUTIONS = {'640x360': (640, 360), '1280x720': (1280, 720), '1920x1080': (1920, 1080)}
# RTSP path of that stream on a source node, next to the main `cam` path.
ANALYSIS_PATH = 'analysis'
# Sony IMX415 (3864x2192 full readout, at most 15.75 fps): 16:9 outputs that keep the
# full sensor field of view. The largest output is the full-width 4K picture.
MAX_WIDTH, MAX_HEIGHT = 3864, 2192
VIDEO_MAX_FPS = {(640, 360): 15, (1280, 720): 15, (1920, 1080): 15,
                 (2560, 1440): 15, (3840, 2160): 15}
UPDATE_FIELDS = {'capture_mode', 'snapshot_interval_ms', 'shutter_us', 'width', 'height', 'fps', 'rotation',
                 'bitrate', 'analysis_fps', 'analysis_resolution', 'analysis_quality', 'gain', 'awb'}
# Image rotation in degrees, applied by the camera source (sensor flips).
ROTATIONS = (0, 180)
SHUTTERS = (0, 200, 500, 1000, 2000, 4000, 8000, 10000, 20000, 40000)
# Analogue gain (0 = automatic) and libcamera white-balance modes. A fixed gain and white
# balance keep a uniform scene from "breathing" between frames, which detection reads as change.
MAX_GAIN = 16
AWB_MODES = ('auto', 'incandescent', 'tungsten', 'fluorescent', 'indoor', 'daylight', 'cloudy')


def analysis_dimensions(settings):
    return ANALYSIS_RESOLUTIONS.get(settings.get('analysis_resolution'), (settings['width'], settings['height']))


def validate(data):
    result = dict(DEFAULTS, **data)
    for key in ('width', 'height', 'bitrate', 'snapshot_interval_ms', 'shutter_us', 'analysis_fps', 'analysis_quality'):
        value = result[key]
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or int(value) != value:
            raise ValueError('Capture settings must contain finite numeric values')
        result[key] = int(value)
    if (result['capture_mode'] not in ('video', 'snapshots')
            or not 16 <= result['width'] <= MAX_WIDTH or not 16 <= result['height'] <= MAX_HEIGHT
            or result['width'] % 2 or result['height'] % 2
            or isinstance(result['fps'], bool) or not isinstance(result['fps'], (int, float))
            or not math.isfinite(result['fps']) or not 1 <= result['fps'] <= 240
            or not 100000 <= result['bitrate'] <= 50000000
            or result['snapshot_interval_ms'] not in INTERVALS
            or result['shutter_us'] not in SHUTTERS
            or isinstance(result['rotation'], bool) or result['rotation'] not in ROTATIONS
            or (result['capture_mode'] == 'video' and
                (VIDEO_MAX_FPS.get((result['width'], result['height'])) is None
                 or result['fps'] > VIDEO_MAX_FPS[(result['width'], result['height'])]))):
        raise ValueError('Invalid capture mode, resolution, frame rate or exposure')
    if (result['analysis_fps'] not in ANALYSIS_FPS
            or (result['analysis_fps'] and (result['capture_mode'] != 'video' or result['analysis_fps'] > result['fps']))):
        raise ValueError('The analysis stream needs video mode and at most the video frame rate')
    gain = result['gain']
    if (isinstance(gain, bool) or not isinstance(gain, (int, float)) or not math.isfinite(gain)
            or not 0 <= gain <= MAX_GAIN or result['awb'] not in AWB_MODES):
        raise ValueError('Invalid gain or white balance')
    result['gain'] = int(gain) if gain == int(gain) else float(gain)
    if result['analysis_resolution'] not in ('main', *ANALYSIS_RESOLUTIONS) or not 1 <= result['analysis_quality'] <= 100:
        raise ValueError('Invalid analysis resolution or JPEG quality')
    if result['analysis_fps']:
        width, height = analysis_dimensions(result)
        if width > result['width'] or height > result['height']:
            raise ValueError('The analysis resolution must fit the main video resolution')
        if (width, height) == (result['width'], result['height']):
            result['analysis_resolution'] = 'main'
    else:
        result.update(analysis_resolution='main', analysis_quality=DEFAULT_ANALYSIS_QUALITY)
    period_us = result['snapshot_interval_ms'] * 1000 if result['capture_mode'] == 'snapshots' else 1e6 / result['fps']
    if result['shutter_us'] > period_us:
        raise ValueError('Exposure exceeds frame interval; select a shorter exposure or Auto')
    return {key: result[key] for key in DEFAULTS}


def validate_update(current, data):
    if not isinstance(data, dict) or set(data) - UPDATE_FIELDS:
        raise ValueError('Unsupported capture setting')
    result = validate(dict(current, **data))
    if result['capture_mode'] == 'video' and {'width', 'height', 'fps'} & set(data):
        maximum = VIDEO_MAX_FPS.get((result['width'], result['height']))
        requested_fps = data.get('fps', result['fps'])
        if maximum is None or requested_fps > maximum:
            raise ValueError('Unsupported video resolution or frame rate')
    return result
