"""Zero capture validation, atomic publisher updates and access restrictions."""
from http.server import ThreadingHTTPServer
import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from app.cameras.zero_control import CaptureControl, Handler, NodeHealth, CAPABILITIES


class ZeroCaptureTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.path = Path(self.directory.name) / 'mediamtx.json'
        config = json.loads(Path('config/zero2w-camera.example.json').read_text())
        config['paths']['cam']['rpiCameraMode'] = '1296:972:10:P'
        self.path.write_text(json.dumps(config))
        self.control = CaptureControl(self.path)

    def test_persistent_updates_keep_transport_and_field_of_view(self):
        before = self.control.config()
        for width, height in ((1920, 1080), (640, 360), (1280, 720)):
            with self.subTest(width=width):
                self.control.update(dict(width=width, height=height, fps=5))
                restarted = CaptureControl(self.path)
                settings = restarted.settings()
                self.assertEqual((settings['width'], settings['height'], settings['fps']), (width, height, 5))
                saved = restarted.config()
                camera = saved['paths']['cam']
                self.assertEqual(camera['rpiCameraCodec'], 'hardwareH264')
                self.assertEqual(camera['rpiCameraIDRPeriod'], 5)
                self.assertEqual(camera['rpiCameraMode'], '2592:1944:10:P' if width == 1920 else '1296:972:10:P')
                self.assertEqual(saved['authInternalUsers'], before['authInternalUsers'])
                self.assertEqual(saved['rtspTransports'], before['rtspTransports'])
                self.assertEqual(list(Path(self.directory.name).iterdir()), [self.path])

    def test_unsupported_updates_leave_publisher_config_unchanged(self):
        original = self.path.read_bytes()
        for body in (None, [], {'width': 2560, 'height': 1440}, {'width': True},
                     {'capture_mode': 'snapshots'}, {'fps': 30}, {'fps': 7},
                     {'shutter_us': 10000}, {'shutter_us': 300}, {'bitrate': 3000000}, {'analysis_fps': 6},
                     {'analysis_fps': True}, {'analysis_fps': 2.5},
                     {'analysis_fps': 4, 'analysis_resolution': '960x540'},
                     {'analysis_fps': 4, 'analysis_resolution': '1920x1080'},
                     {'analysis_fps': 4, 'analysis_quality': 101}, {'analysis_quality': True},
                     {'runOnInit': 'malicious'}, {'snapshot_interval_ms': 500}):
            with self.subTest(body=body), self.assertRaises(ValueError):
                self.control.update(body)
            self.assertEqual(self.path.read_bytes(), original)

    def test_fixed_exposure_and_bitrate_reach_the_publisher_and_persist(self):
        self.control.update(dict(shutter_us=1000, bitrate=6000000))
        camera = self.control.config()['paths']['cam']
        self.assertEqual((camera['rpiCameraShutter'], camera['rpiCameraBitrate']), (1000, 6000000))
        settings = CaptureControl(self.path).settings()
        self.assertEqual((settings['shutter_us'], settings['bitrate']), (1000, 6000000))
        # Automatic exposure is MediaMTX's shutter value 0.
        self.control.update(dict(shutter_us=0))
        self.assertEqual(self.control.config()['paths']['cam']['rpiCameraShutter'], 0)

    def test_node_health_reports_load_memory_and_temperature(self):
        root = Path(self.directory.name)
        (root / 'stat').write_text('cpu 100 0 100 800 0 0 0 0 0 0\n')
        (root / 'meminfo').write_text('MemTotal: 425984 kB\nMemAvailable: 241664 kB\n')
        (root / 'temp').write_text('52100\n')
        health = NodeHealth(root, root / 'temp')
        (root / 'stat').write_text('cpu 130 0 120 850 0 0 0 0 0 0\n')
        self.assertEqual(health.sample(), dict(cpu_percent=50.0, memory_used_mb=180, memory_total_mb=416,
                                               temperature_c=52.1))
        (root / 'temp').unlink()
        (root / 'meminfo').unlink()
        self.assertEqual(health.sample(), {})

    def test_auto_exposure_uses_sensor_timing_only_while_active(self):
        sensor = Path(self.directory.name) / 'v4l-subdev0'
        power_state = sensor / 'device/power/runtime_status'
        power_state.parent.mkdir(parents=True)
        power_state.write_text('active\n')
        with patch('app.cameras.zero_control.exposure_sensor', return_value=sensor), \
                patch('app.cameras.zero_control.subprocess.run') as query:
            query.return_value.stdout = ('exposure: 271\nanalogue_gain: 51\nhorizontal_blanking: 20520\n'
                                         'pixel_rate: 864000000\n\tWidth/Height      : 3864/2192\n')
            empty = dict(actual_exposure_us=None, actual_gain=None)
            self.assertEqual(self.control.live_sample(), dict(actual_exposure_us=7648, actual_gain=5.82))
            query.return_value.stdout = 'incomplete sample'
            self.assertEqual(self.control.live_sample(), empty)
            query.reset_mock()
            power_state.write_text('suspended\n')
            self.assertEqual(self.control.live_sample(), empty)
            power_state.write_text('active\n')
            self.control.update(dict(shutter_us=1000, gain=2))
            self.assertEqual(self.control.live_sample(), empty)
            query.assert_not_called()

    def test_fixed_gain_and_white_balance_reach_the_publisher_and_persist(self):
        self.assertEqual((self.control.settings()['gain'], self.control.settings()['awb']), (0, 'auto'))
        self.control.update(dict(gain=1.5, awb='daylight'))
        camera = self.control.config()['paths']['cam']
        self.assertEqual((camera['rpiCameraGain'], camera['rpiCameraAWB']), (1.5, 'daylight'))
        self.assertIs(type(camera['rpiCameraGain']), float)
        settings = CaptureControl(self.path).settings()
        self.assertEqual((settings['gain'], settings['awb']), (1.5, 'daylight'))
        self.control.update(dict(gain=0, awb='auto'))
        camera = self.control.config()['paths']['cam']
        self.assertEqual((camera['rpiCameraGain'], camera['rpiCameraAWB']), (0.0, 'auto'))
        self.assertEqual(CAPABILITIES['awb_modes'][0], 'auto')
        original = self.path.read_bytes()
        for body in (dict(gain=2.5), dict(gain=20), dict(awb='custom')):
            with self.subTest(body=body), self.assertRaises(ValueError):
                self.control.update(body)
            self.assertEqual(self.path.read_bytes(), original)

    def test_a_hand_edited_bitrate_does_not_block_other_changes(self):
        config = self.control.config()
        config['paths']['cam']['rpiCameraBitrate'] = 3000000
        self.path.write_text(json.dumps(config))
        self.control.update(dict(rotation=180))
        self.assertEqual(self.control.config()['paths']['cam']['rpiCameraBitrate'], 3000000)

    def test_analysis_stream_path_and_read_permission_follow_the_setting(self):
        self.control.update(dict(width=1920, height=1080, fps=15, analysis_fps=4))
        config = self.control.config()
        analysis = config['paths']['analysis']
        self.assertEqual(analysis, dict(
            source='rpiCamera', sourceOnDemand=True, sourceOnDemandStartTimeout='20s',
            sourceOnDemandCloseAfter='5s', rpiCameraSecondary=True, rpiCameraWidth=1920,
            rpiCameraHeight=1080, rpiCameraFPS=4, rpiCameraCodec='mjpeg', rpiCameraMJPEGQuality=75))
        permissions = config['authInternalUsers'][0]['permissions']
        self.assertEqual(permissions, [dict(action='read', path='cam'), dict(action='read', path='analysis')])
        self.assertEqual(CaptureControl(self.path).settings()['analysis_fps'], 4)
        # The stream follows the main resolution and is never duplicated in the permissions.
        self.control.update(dict(width=1280, height=720, fps=10))
        config = self.control.config()
        self.assertEqual((config['paths']['analysis']['rpiCameraWidth'],
                          config['paths']['analysis']['rpiCameraHeight']), (1280, 720))
        self.assertEqual(len(config['authInternalUsers'][0]['permissions']), 2)
        self.assertTrue(self.control.allowed('10.42.0.1'))
        # Off removes the path, so the software JPEG encoder stops with it.
        self.control.update(dict(analysis_fps=0))
        config = self.control.config()
        self.assertNotIn('analysis', config['paths'])
        self.assertEqual(config['authInternalUsers'][0]['permissions'], [dict(action='read', path='cam')])
        self.assertEqual(self.control.settings()['analysis_fps'], 0)

    def test_analysis_resolution_and_quality_are_independent_of_the_main_encoder(self):
        self.control.update(dict(width=1920, height=1080, bitrate=6000000, analysis_fps=4,
                                 analysis_resolution='640x360', analysis_quality=60))
        settings = CaptureControl(self.path).settings()
        self.assertEqual((settings['analysis_resolution'], settings['analysis_quality']), ('640x360', 60))
        self.control.update(dict(width=1280, height=720))
        paths = self.control.config()['paths']
        self.assertEqual((paths['cam']['rpiCameraWidth'], paths['cam']['rpiCameraBitrate']), (1280, 6000000))
        self.assertEqual((paths['analysis']['rpiCameraWidth'], paths['analysis']['rpiCameraHeight'],
                          paths['analysis']['rpiCameraMJPEGQuality']), (640, 360, 60))
        self.control.update(dict(analysis_resolution='main'))
        self.assertEqual(self.control.config()['paths']['analysis']['rpiCameraHeight'], 720)
        self.control.update(dict(analysis_fps=0))
        self.assertEqual(self.control.settings()['analysis_quality'], 75)

    def test_analysis_rate_cannot_exceed_the_video_rate(self):
        self.control.update(dict(fps=5, analysis_fps=5))
        original = self.path.read_bytes()
        with self.assertRaises(ValueError):
            self.control.update(dict(fps=5, analysis_fps=6))
        self.assertEqual(self.path.read_bytes(), original)

    def test_every_advertised_resolution_is_valid_for_mjpeg(self):
        for value in CAPABILITIES['resolutions']:
            width, height = map(int, value.split('x'))
            self.assertEqual(height % 8, 0, value)
        self.assertEqual(CAPABILITIES['analysis_path'], '/analysis')

    def test_imx415_mode_is_preserved_when_output_changes(self):
        config = self.control.config()
        config['paths']['cam']['rpiCameraMode'] = '3864:2192:10:P'
        self.path.write_text(json.dumps(config))

        self.control.update(dict(width=640, height=360, fps=5))

        self.assertEqual(self.control.config()['paths']['cam']['rpiCameraMode'], '3864:2192:10:P')

    def test_rotation_maps_to_both_publisher_flips_and_persists(self):
        self.assertEqual(self.control.settings()['rotation'], 0)
        self.control.update(dict(rotation=180))
        camera = self.control.config()['paths']['cam']
        self.assertIs(camera['rpiCameraHFlip'], True)
        self.assertIs(camera['rpiCameraVFlip'], True)
        self.assertEqual(CaptureControl(self.path).settings()['rotation'], 180)
        # A later resolution change keeps the rotation.
        self.control.update(dict(width=640, height=360, fps=5))
        self.assertEqual(self.control.settings()['rotation'], 180)
        self.control.update(dict(rotation=0))
        camera = self.control.config()['paths']['cam']
        self.assertEqual((camera['rpiCameraHFlip'], camera['rpiCameraVFlip']), (False, False))
        self.assertEqual(self.control.settings()['rotation'], 0)

    def test_invalid_rotation_leaves_publisher_config_unchanged(self):
        original = self.path.read_bytes()
        for rotation in (90, 270, True, '180', None):
            with self.subTest(rotation=rotation), self.assertRaises(ValueError):
                self.control.update(dict(rotation=rotation))
            self.assertEqual(self.path.read_bytes(), original)

    def test_access_is_limited_to_configured_reader_ips(self):
        self.assertTrue(self.control.allowed('10.42.0.1'))
        self.assertTrue(self.control.allowed('127.0.0.1'))
        self.assertFalse(self.control.allowed('10.42.0.110'))
        self.assertFalse(self.control.allowed('192.168.1.1'))

    def test_http_settings_capabilities_and_control_header(self):
        server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        server.control = self.control
        server.health = NodeHealth()
        thread = threading.Thread(target=server.serve_forever)
        thread.start()
        try:
            base = f'http://127.0.0.1:{server.server_port}'
            with patch('app.cameras.zero_control.exposure_sensor', return_value=None):
                with urlopen(base + '/api/capabilities') as response:
                    self.assertEqual(json.load(response), CAPABILITIES)
            with patch('app.cameras.zero_control.exposure_sensor', return_value=Path('/sys/class/video4linux/v4l-subdev0')), \
                    patch.object(self.control, 'live_sample', return_value={'actual_exposure_us': 7648, 'actual_gain': 5.82}):
                with urlopen(base + '/api/capabilities') as response:
                    self.assertTrue(json.load(response)['live_exposure'])
                with urlopen(base + '/api/exposure') as response:
                    self.assertEqual(json.load(response), {'actual_exposure_us': 7648, 'actual_gain': 5.82})
            body = json.dumps(dict(width=1920, height=1080, fps=10)).encode()
            with self.assertRaises(HTTPError) as caught:
                urlopen(Request(base + '/api/config', data=body))
            self.assertEqual(caught.exception.code, 403)
            with urlopen(Request(base + '/api/config', data=body, headers={'X-Camera-Control': '1'})) as response:
                self.assertEqual(json.load(response)['width'], 1920)
            with urlopen(base + '/api/config') as response:
                self.assertEqual(json.load(response)['height'], 1080)
        finally:
            server.shutdown()
            server.server_close()
            thread.join()
