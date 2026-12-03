"""Generate a private MediaMTX config and share one upstream per RTSP camera."""
import json
import os
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit
import uuid

try:
    from .capture_settings import ANALYSIS_PATH
except ImportError:
    from capture_settings import ANALYSIS_PATH


def node_analysis_url(camera):
    """The analysis stream next to the main path of a camera with a BMS capture agent."""
    parsed = urlsplit(camera['url'])
    if parsed.scheme != 'rtsp' or not camera.get('capture_url'):
        return ''
    return urlunsplit(parsed._replace(path='/' + ANALYSIS_PATH, query='', fragment=''))


class StreamHub:
    def __init__(self, config_path, template_path, rtsp_url):
        self.path = Path(config_path)
        self.template = json.loads(Path(template_path).read_text())
        self.url = rtsp_url.rstrip('/')
        self.previous = None

    def source_url(self, camera):
        if urlsplit(camera['url']).scheme != 'rtsp':
            return camera['url']
        return self.url + '/' + camera['id']

    def analysis_url(self, camera):
        return self.url + '/' + camera['id'] + '/' + ANALYSIS_PATH if node_analysis_url(camera) else ''

    def sync(self, cameras):
        config = dict(self.template)
        config['paths'] = {
            camera['id']: dict(source=camera['url'], rtspTransport='tcp',
                               sourceOnDemand=True, sourceOnDemandStartTimeout='15s',
                               sourceOnDemandCloseAfter='3s')
            for camera in cameras if urlsplit(camera['url']).scheme == 'rtsp'
        }
        # Camera IDs cannot contain '/', so these relay paths never collide with a camera.
        config['paths'].update({
            camera['id'] + '/' + ANALYSIS_PATH: dict(source=node_analysis_url(camera), rtspTransport='tcp',
                                                     sourceOnDemand=True, sourceOnDemandStartTimeout='15s',
                                                     sourceOnDemandCloseAfter='3s')
            for camera in cameras if node_analysis_url(camera)
        })
        # JSON is valid YAML. Keep credentials out of tracked files and logs.
        content = json.dumps(config, indent=2) + '\n'
        if content == self.previous and self.path.exists():
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_name('hub.' + uuid.uuid4().hex + '.tmp')
        descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        try:
            with os.fdopen(descriptor, 'w') as stream:
                stream.write(content)
            temporary.replace(self.path)
        finally:
            temporary.unlink(missing_ok=True)
        self.previous = content
