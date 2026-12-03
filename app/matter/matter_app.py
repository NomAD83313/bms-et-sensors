import base64
import binascii
import json
import os
import re
import threading
import time
from typing import Any

from flask import Flask, Response, jsonify, request, send_from_directory
from influxdb_client import InfluxDBClient, Point, WritePrecision  # type: ignore
from influxdb_client.client.write_api import SYNCHRONOUS  # type: ignore
from websocket import WebSocketApp  # type: ignore

try:
    from .matter_control import control_target_action, control_target_payload, get_docker_client
    from .matter_commands import MatterCommandClient, supports_air_reboot, supports_standard_command
    from .matter_wifi_commissioning import run_wifi_commissioning
    from .matter_nodes import fetch_matter_node_snapshot
    from .matter_polling import MatterPollingService, PollingConfig
    from .matter_snapshot_cache import MatterNodeSnapshotCache
    from .otbr_diag import otbr_diag_snapshot
    from .matter_payload import extract_event
    from .thread_diag import parse_thread_diag_lines, record_to_dict
    from .thread_diag_store import ThreadDiagStore
    from .thread_diag_transport import load_transport_lines
    from .thread_topology import build_thread_topology
    from .thread_topology_parse import build_matter_inventory
    from .matter_ui import INDEX_HTML
except ImportError:
    from matter_control import control_target_action, control_target_payload, get_docker_client
    from matter_commands import MatterCommandClient, supports_air_reboot, supports_standard_command
    from matter_wifi_commissioning import run_wifi_commissioning
    from matter_nodes import fetch_matter_node_snapshot
    from matter_polling import MatterPollingService, PollingConfig
    from matter_snapshot_cache import MatterNodeSnapshotCache
    from otbr_diag import otbr_diag_snapshot
    from matter_payload import extract_event
    from thread_diag import parse_thread_diag_lines, record_to_dict
    from thread_diag_store import ThreadDiagStore
    from thread_diag_transport import load_transport_lines
    from thread_topology import build_thread_topology
    from thread_topology_parse import build_matter_inventory
    from matter_ui import INDEX_HTML


MATTER_APP_PORT = int(os.getenv("MATTER_APP_PORT", "3060"))
MATTER_SERVER_WS_URL = os.getenv("MATTER_SERVER_WS_URL", "ws://host.docker.internal:5580/ws").strip()
MATTER_WS_RECONNECT_SEC = float(os.getenv("MATTER_WS_RECONNECT_SEC", "3.0"))
MATTER_WS_PING_INTERVAL_SEC = int(os.getenv("MATTER_WS_PING_INTERVAL_SEC", "20"))
MATTER_WS_PING_TIMEOUT_SEC = int(os.getenv("MATTER_WS_PING_TIMEOUT_SEC", "10"))
MATTER_POLL_INTERVAL_SEC = float(os.getenv("MATTER_POLL_INTERVAL_SEC", "60"))
MATTER_POLL_NODE_ID = int(os.getenv("MATTER_POLL_NODE_ID", "1"))
MATTER_POLL_BATTERY_ENDPOINT_ID = int(os.getenv("MATTER_POLL_BATTERY_ENDPOINT_ID", "5"))
MATTER_INFLUX_MEASUREMENT = os.getenv("MATTER_INFLUX_MEASUREMENT", "matter_sensor").strip() or "matter_sensor"
MATTER_SOURCE_TAG = os.getenv("MATTER_SOURCE_TAG", "matter-server").strip() or "matter-server"
INFLUX_URL = os.getenv("INFLUX_URL", "http://influxdb:8086").strip()
INFLUX_ORG = os.getenv("INFLUX_ORG", "").strip()
INFLUX_BUCKET = os.getenv("INFLUX_BUCKET", "").strip()
INFLUX_TOKEN = os.getenv("INFLUX_TOKEN", "").strip()
MATTER_THREAD_DIAG_STATE_FILE = os.getenv("MATTER_THREAD_DIAG_STATE_FILE", "/data/thread-diag.json").strip()
MATTER_THREAD_DIAG_SOURCE = os.getenv("MATTER_THREAD_DIAG_SOURCE", "off").strip().lower()
MATTER_THREAD_DIAG_FILE = os.getenv("MATTER_THREAD_DIAG_FILE", "/data/thread-diag-feed.txt").strip()
MATTER_THREAD_DIAG_HTTP_URL = os.getenv("MATTER_THREAD_DIAG_HTTP_URL", "").strip()
MATTER_THREAD_DIAG_POLL_SEC = float(os.getenv("MATTER_THREAD_DIAG_POLL_SEC", "5.0"))
MATTER_THREAD_DIAG_HTTP_TIMEOUT_SEC = float(os.getenv("MATTER_THREAD_DIAG_HTTP_TIMEOUT_SEC", "5.0"))
MATTER_NODE_SNAPSHOT_TTL_SEC = float(os.getenv("MATTER_NODE_SNAPSHOT_TTL_SEC", "2.0"))
MATTER_NODE_REBOOT_EVENT_TRIGGER = int(os.getenv("MATTER_NODE_REBOOT_EVENT_TRIGGER", "0xFFF10001"), 0)


def _load_reboot_enable_key() -> str:
    key_hex = os.getenv("MATTER_NODE_REBOOT_ENABLE_KEY", "").strip()
    if key_hex:
        if not re.fullmatch(r"[0-9A-Fa-f]{32}", key_hex):
            return ""
        return base64.b64encode(bytes.fromhex(key_hex)).decode("ascii")

    key_b64 = os.getenv("MATTER_NODE_REBOOT_ENABLE_KEY_B64", "").strip()
    try:
        return key_b64 if len(base64.b64decode(key_b64, validate=True)) == 16 else ""
    except (binascii.Error, ValueError):
        return ""


MATTER_NODE_REBOOT_ENABLE_KEY_B64 = _load_reboot_enable_key()

app = Flask(__name__)
MATTER_STANDARD_COMMANDS: dict[tuple[int, str], dict[str, Any]] = {
    (3, "Identify"): {"payload": {"identifyTime": 5}},
    (6, "Off"): {"payload": {}},
    (6, "On"): {"payload": {}},
    (6, "Toggle"): {"payload": {}},
}
_state_lock = threading.Lock()
_influx_lock = threading.Lock()
_otbr_diag_lock = threading.Lock()
_influx_client: InfluxDBClient | None = None
_influx_write_api: Any = None
_last_good_otbr_diag: dict[str, Any] | None = None
_matter_command_client = MatterCommandClient(MATTER_SERVER_WS_URL)
_matter_nodes_cache = MatterNodeSnapshotCache(
    fetch_snapshot=lambda: fetch_matter_node_snapshot(MATTER_SERVER_WS_URL),
    ttl_sec=lambda: MATTER_NODE_SNAPSHOT_TTL_SEC,
)
_stop_event = threading.Event()
_collector_thread: threading.Thread | None = None
_poller_thread: threading.Thread | None = None
_thread_diag_transport_thread: threading.Thread | None = None
_thread_diag_store = ThreadDiagStore(state_file=MATTER_THREAD_DIAG_STATE_FILE)

_state: dict[str, Any] = {
    "started_at": time.time(),
    "connected": False,
    "events_received": 0,
    "events_written": 0,
    "write_errors": 0,
    "parse_errors": 0,
    "reconnects": 0,
    "last_message_at": None,
    "last_connect_at": None,
    "last_disconnect_at": None,
    "last_event_type": None,
    "last_error": "",
    "thread_diag_transport_source": MATTER_THREAD_DIAG_SOURCE or "off",
    "thread_diag_transport_enabled": MATTER_THREAD_DIAG_SOURCE not in {"", "off", "disabled", "none"},
    "thread_diag_transport_last_fetch_at": None,
    "thread_diag_transport_last_ingest_at": None,
    "thread_diag_transport_last_line_count": 0,
    "thread_diag_transport_last_accepted": 0,
    "thread_diag_transport_last_rejected": 0,
    "thread_diag_transport_last_error": "",
}

_NO_STORE_PATHS = {
    "/",
    "/health",
    "/openthread/diag",
    "/thread-diag",
    "/thread-topology",
    "/wifi-nodes",
}

def _log(message: str) -> None:
    print(f"[matter-collector] {message}", flush=True)


def _set_state(**updates: Any) -> None:
    with _state_lock:
        _state.update(updates)


def _bump(name: str, inc: int = 1) -> None:
    with _state_lock:
        _state[name] = int(_state.get(name, 0)) + inc


def _state_snapshot() -> dict[str, Any]:
    with _state_lock:
        snap = dict(_state)
    now = time.time()
    last_message_at = snap.get("last_message_at")
    snap["last_message_age_sec"] = round(now - last_message_at, 1) if isinstance(last_message_at, (int, float)) else None
    return snap


def _ensure_influx_writer() -> Any | None:
    global _influx_client, _influx_write_api
    if not (INFLUX_URL and INFLUX_ORG and INFLUX_BUCKET and INFLUX_TOKEN):
        return None
    with _influx_lock:
        if _influx_write_api is not None:
            return _influx_write_api
        try:
            _influx_client = InfluxDBClient(url=INFLUX_URL, token=INFLUX_TOKEN, org=INFLUX_ORG)
            _influx_write_api = _influx_client.write_api(write_options=SYNCHRONOUS)
            _log("influx writer ready")
            return _influx_write_api
        except Exception as exc:
            _set_state(last_error=f"influx_init_error: {exc}")
            return None


def _write_event(record: dict[str, Any]) -> bool:
    writer = _ensure_influx_writer()
    if writer is None:
        _bump("write_errors")
        return False
    try:
        point = Point(MATTER_INFLUX_MEASUREMENT).tag("source", MATTER_SOURCE_TAG).tag("event_type", record["event_type"])
        for tag_key, tag_value in record["tags"].items():
            point = point.tag(tag_key, str(tag_value))
        for field_key, field_value in record["fields"].items():
            point = point.field(field_key, field_value)
        writer.write(bucket=INFLUX_BUCKET, org=INFLUX_ORG, record=point, write_precision=WritePrecision.NS)
        _bump("events_written")
        return True
    except Exception as exc:
        _set_state(last_error=f"influx_write_error: {exc}")
        _bump("write_errors")
        return False


def _on_open(_ws: WebSocketApp) -> None:
    now = time.time()
    _set_state(connected=True, last_connect_at=now, last_error="")
    _log("websocket connected")
    ssid = os.getenv("AP_SSID", "")
    credentials = os.getenv("AP_PASSWORD", "")
    if ssid and credentials:
        try:
            _ws.send(json.dumps({
                "message_id": "sync-local-ap",
                "command": "set_wifi_credentials",
                "args": {"ssid": ssid, "credentials": credentials},
            }))
        except Exception:
            _log("Could not send local AP settings to Matter Server")
    try:
        # Matter server emits node/attribute updates only after start_listening.
        _ws.send(
            json.dumps(
                {
                    "message_id": "1",
                    "command": "start_listening",
                    "args": {},
                }
            )
        )
    except Exception as exc:
        _set_state(last_error=f"start_listening_error: {exc}")


def _on_close(_ws: WebSocketApp, close_status_code: Any, close_msg: Any) -> None:
    now = time.time()
    _set_state(connected=False, last_disconnect_at=now)
    if close_status_code is not None or close_msg:
        _set_state(last_error=f"ws_closed code={close_status_code} msg={close_msg}")
    _log(f"websocket closed code={close_status_code} msg={close_msg}")


def _on_error(_ws: WebSocketApp, error: Any) -> None:
    _set_state(last_error=f"ws_error: {error}")
    _log(f"websocket error: {error}")


def _on_message(_ws: WebSocketApp, raw_message: str) -> None:
    _bump("events_received")
    _set_state(last_message_at=time.time())
    try:
        payload = json.loads(raw_message)
    except Exception:
        _bump("parse_errors")
        _set_state(last_error="json_parse_error")
        return

    if isinstance(payload, dict) and payload.get("message_id") == "sync-local-ap":
        if "error_code" in payload:
            _log("Matter Server rejected local AP settings")
        else:
            _log("Matter Server Wi-Fi configured from the local AP settings")
        return
    if not (isinstance(payload, dict) and isinstance(payload.get("event"), str)):
        return

    payload = dict(payload)
    payload["event_type"] = payload.get("event")

    record = extract_event(payload)
    if record is None:
        return

    _set_state(last_event_type=record["event_type"])
    _write_event(record)


def _collect_forever() -> None:
    while not _stop_event.is_set():
        _bump("reconnects")
        ws = WebSocketApp(
            MATTER_SERVER_WS_URL,
            on_open=_on_open,
            on_close=_on_close,
            on_error=_on_error,
            on_message=_on_message,
        )
        try:
            ws.run_forever(
                ping_interval=MATTER_WS_PING_INTERVAL_SEC,
                ping_timeout=MATTER_WS_PING_TIMEOUT_SEC,
            )
        except Exception as exc:
            _set_state(last_error=f"ws_run_error: {exc}", connected=False)
            _log(f"websocket run error: {exc}")
        if _stop_event.is_set():
            break
        time.sleep(max(0.5, MATTER_WS_RECONNECT_SEC))


def _read_attribute_once(node_id: int, attribute_path: str) -> Any | None:
    return _matter_command_client.read_attribute(node_id, attribute_path)


def _fetch_otbr_diag_snapshot(timeout_sec: float = 5.0) -> dict[str, Any]:
    global _last_good_otbr_diag
    try:
        diag = otbr_diag_snapshot(get_docker_client())
    except Exception:
        with _otbr_diag_lock:
            return dict(_last_good_otbr_diag or {})

    meshdiag_routers = (
        (((diag.get("meshdiag") or {}).get("topology_children") or {}).get("parsed") or {}).get("routers") or []
    )
    is_good = bool(diag.get("available")) and not diag.get("errors") and bool(meshdiag_routers)
    with _otbr_diag_lock:
        if is_good:
            _last_good_otbr_diag = dict(diag)
            return diag
        if _last_good_otbr_diag is not None:
            cached = dict(_last_good_otbr_diag)
            cached["cached_due_to_incomplete_snapshot"] = True
            cached["latest_errors"] = list(diag.get("errors") or [])
            return cached
    return diag


def _matter_ws_request(command: str, args: dict[str, Any], timeout_sec: float = 8.0) -> dict[str, Any]:
    return _matter_command_client.request(command, args, timeout_sec=timeout_sec)


def _node_supports_standard_command(node_id: int, endpoint_id: int, cluster_id: int, command_name: str) -> bool:
    nodes = _get_matter_node_snapshot_cached(blocking=True)
    return supports_standard_command(nodes, node_id, endpoint_id, cluster_id, command_name)


def _node_supports_air_reboot(node_id: int) -> bool:
    nodes = _get_matter_node_snapshot_cached(blocking=True)
    return supports_air_reboot(nodes, node_id)


def _reset_matter_nodes_snapshot_cache() -> None:
    _matter_nodes_cache.reset()


def _refresh_matter_node_snapshot_cache() -> list[dict[str, Any]]:
    return _matter_nodes_cache.refresh()


def _trigger_matter_node_snapshot_refresh(force: bool = False, blocking: bool = False) -> bool:
    return _matter_nodes_cache.trigger_refresh(
        force=force,
        blocking=blocking,
        on_error=lambda exc: _set_state(last_error=f"matter_snapshot_refresh_error: {exc}"),
    )


def _get_matter_node_snapshot_cached(force: bool = False, blocking: bool = True) -> list[dict[str, Any]]:
    return _matter_nodes_cache.get(
        force=force,
        blocking=blocking,
        on_error=lambda exc: _set_state(last_error=f"matter_snapshot_refresh_error: {exc}"),
    )


def _matter_node_snapshot_pending() -> bool:
    return _matter_nodes_cache.pending()


def _record_poll_event(record: dict[str, Any]) -> None:
    _bump("events_received")
    _set_state(last_message_at=time.time(), last_event_type=record["event_type"])
    _write_event(record)


def _poll_node_snapshot_once() -> None:
    service = MatterPollingService(
        PollingConfig(
            interval_sec=MATTER_POLL_INTERVAL_SEC,
            primary_node_id=MATTER_POLL_NODE_ID,
            battery_endpoint_id=MATTER_POLL_BATTERY_ENDPOINT_ID,
        ),
        read_attribute=_read_attribute_once,
        get_node_snapshot=lambda: _get_matter_node_snapshot_cached(blocking=False),
        record_event=_record_poll_event,
        log=_log,
    )
    service.poll_once()


def _poll_forever() -> None:
    while not _stop_event.is_set():
        _poll_node_snapshot_once()
        wait_sec = max(2.0, MATTER_POLL_INTERVAL_SEC)
        _stop_event.wait(wait_sec)


def _thread_diag_transport_forever() -> None:
    wait_sec = max(1.0, MATTER_THREAD_DIAG_POLL_SEC)
    while not _stop_event.is_set():
        try:
            lines = load_transport_lines(
                MATTER_THREAD_DIAG_SOURCE,
                file_path=MATTER_THREAD_DIAG_FILE,
                http_url=MATTER_THREAD_DIAG_HTTP_URL,
                timeout_sec=MATTER_THREAD_DIAG_HTTP_TIMEOUT_SEC,
            )
            _set_state(
                thread_diag_transport_last_fetch_at=time.time(),
                thread_diag_transport_last_line_count=len(lines),
                thread_diag_transport_last_error="",
            )
            if lines:
                records, errors = parse_thread_diag_lines(lines)
                _thread_diag_store.ingest_records(records)
                _set_state(
                    thread_diag_transport_last_ingest_at=time.time(),
                    thread_diag_transport_last_accepted=len(records),
                    thread_diag_transport_last_rejected=len(errors),
                    thread_diag_transport_last_error="" if not errors else f"rejected={len(errors)}",
                )
        except FileNotFoundError:
            _set_state(
                thread_diag_transport_last_fetch_at=time.time(),
                thread_diag_transport_last_line_count=0,
                thread_diag_transport_last_error="file_not_found",
            )
        except Exception as exc:
            _set_state(
                thread_diag_transport_last_fetch_at=time.time(),
                thread_diag_transport_last_line_count=0,
                thread_diag_transport_last_error=str(exc),
            )
            _log(f"thread diag transport error: {exc}")
        _stop_event.wait(wait_sec)


def _start_collector_once() -> None:
    global _collector_thread, _poller_thread, _thread_diag_transport_thread
    if _collector_thread and _collector_thread.is_alive():
        pass
    else:
        _collector_thread = threading.Thread(target=_collect_forever, name="matter-collector", daemon=True)
        _collector_thread.start()

    if MATTER_POLL_INTERVAL_SEC > 0 and not (_poller_thread and _poller_thread.is_alive()):
        _poller_thread = threading.Thread(target=_poll_forever, name="matter-poller", daemon=True)
        _poller_thread.start()

    if (
        MATTER_THREAD_DIAG_SOURCE not in {"", "off", "disabled", "none"}
        and not (_thread_diag_transport_thread and _thread_diag_transport_thread.is_alive())
    ):
        _thread_diag_transport_thread = threading.Thread(
            target=_thread_diag_transport_forever,
            name="thread-diag-transport",
            daemon=True,
        )
        _thread_diag_transport_thread.start()

    _trigger_matter_node_snapshot_refresh(force=True, blocking=False)


def _extract_thread_diag_lines() -> list[str]:
    if request.is_json:
        payload = request.get_json(silent=True)
        if isinstance(payload, dict):
            line = payload.get("line")
            lines = payload.get("lines")
            if isinstance(line, str):
                return [line]
            if isinstance(lines, list):
                return [str(item) for item in lines if str(item).strip()]
        if isinstance(payload, list):
            return [str(item) for item in payload if str(item).strip()]
    raw = request.get_data(as_text=True) or ""
    return [line.strip() for line in raw.splitlines() if line.strip()]


@app.route("/health", methods=["GET"])
def health() -> Any:
    snap = _state_snapshot()
    influx_ready = _ensure_influx_writer() is not None
    status = "ok" if snap["connected"] and influx_ready else "degraded"
    return jsonify(_health_payload(status, snap, influx_ready))


def _health_payload(status: str, snap: dict[str, Any], influx_ready: bool) -> dict[str, Any]:
    thread_diag_snapshot = _thread_diag_store.snapshot()
    return dict(
        status=status,
        connected=bool(snap["connected"]),
        influx_ready=influx_ready,
        ws_url=MATTER_SERVER_WS_URL,
        influx_url=INFLUX_URL,
        influx_org=INFLUX_ORG,
        influx_bucket=INFLUX_BUCKET,
        events_received=snap["events_received"],
        events_written=snap["events_written"],
        write_errors=snap["write_errors"],
        parse_errors=snap["parse_errors"],
        reconnects=snap["reconnects"],
        last_message_age_sec=snap["last_message_age_sec"],
        last_event_type=snap["last_event_type"],
        last_error=snap["last_error"],
        thread_diag=thread_diag_snapshot,
        thread_diag_transport=dict(
            source=snap["thread_diag_transport_source"],
            enabled=bool(snap["thread_diag_transport_enabled"]),
            file_path=MATTER_THREAD_DIAG_FILE if MATTER_THREAD_DIAG_SOURCE == "file" else "",
            http_url=MATTER_THREAD_DIAG_HTTP_URL if MATTER_THREAD_DIAG_SOURCE == "http" else "",
            poll_sec=MATTER_THREAD_DIAG_POLL_SEC,
            last_fetch_at=snap["thread_diag_transport_last_fetch_at"],
            last_ingest_at=snap["thread_diag_transport_last_ingest_at"],
            last_line_count=snap["thread_diag_transport_last_line_count"],
            last_accepted=snap["thread_diag_transport_last_accepted"],
            last_rejected=snap["thread_diag_transport_last_rejected"],
            last_error=snap["thread_diag_transport_last_error"],
        ),
    )


@app.route("/thread-diag", methods=["POST"])
def thread_diag_ingest() -> Any:
    lines = _extract_thread_diag_lines()
    if not lines:
        return jsonify(success=False, accepted=0, rejected=0, errors=[{"error": "no lines provided"}]), 400
    records, errors = parse_thread_diag_lines(lines)
    _thread_diag_store.ingest_records(records)
    return jsonify(
        success=True,
        accepted=len(records),
        rejected=len(errors),
        records=[record_to_dict(record) for record in records],
        errors=errors,
        thread_diag=_thread_diag_store.snapshot(),
    )


@app.route("/thread-diag", methods=["GET"])
def thread_diag_snapshot() -> Any:
    return jsonify(success=True, thread_diag=_thread_diag_store.snapshot())


@app.route("/openthread/diag", methods=["GET"])
def openthread_diag_snapshot() -> Any:
    diag = _fetch_otbr_diag_snapshot(timeout_sec=MATTER_THREAD_DIAG_HTTP_TIMEOUT_SEC)
    status = "ok" if diag.get("available") and not diag.get("errors") else "degraded"
    return jsonify(success=True, status=status, diag=diag)


@app.route("/control/openthread/health", methods=["GET"])
def openthread_control_health() -> Any:
    payload = control_target_payload("openthread")
    return jsonify(success=True, openthread=payload, services=payload["services"])


@app.route("/control/openthread/<action>", methods=["POST"])
def openthread_control_action(action: str) -> Any:
    result = control_target_action("openthread", action)
    status_code = 200 if result.get("success") else 400
    return jsonify(result), status_code


@app.route("/control/matter-server/health", methods=["GET"])
def matter_server_control_health() -> Any:
    payload = control_target_payload("matter-server")
    return jsonify(success=True, matter_server=payload, services=payload["services"])


@app.route("/control/matter-server/<action>", methods=["POST"])
def matter_server_control_action(action: str) -> Any:
    result = control_target_action("matter-server", action)
    status_code = 200 if result.get("success") else 400
    return jsonify(result), status_code


@app.route("/nodes/<int:node_id>/commands", methods=["POST"])
def matter_node_standard_command(node_id: int) -> Any:
    payload = request.get_json(silent=True) if request.is_json else {}
    if not isinstance(payload, dict):
        payload = {}
    endpoint_id = payload.get("endpoint_id")
    cluster_id = payload.get("cluster_id")
    command_name = str(payload.get("command_name") or "").strip()
    try:
        endpoint_id = int(endpoint_id)
        cluster_id = int(cluster_id)
    except (TypeError, ValueError):
        return jsonify(success=False, error="invalid_endpoint_or_cluster"), 400

    command_spec = MATTER_STANDARD_COMMANDS.get((cluster_id, command_name))
    if command_spec is None:
        return jsonify(success=False, error="unsupported_standard_command"), 400
    if not _node_supports_standard_command(node_id, endpoint_id, cluster_id, command_name):
        return jsonify(success=False, error="command_not_advertised_by_node"), 400

    args = {
        "node_id": node_id,
        "endpoint_id": endpoint_id,
        "cluster_id": cluster_id,
        "command_name": command_name,
        "payload": dict(command_spec["payload"]),
    }
    result = _matter_ws_request("device_command", args)
    if "error_code" in result:
        return jsonify(success=False, error=result.get("details") or "matter_command_failed", matter=result), 502

    _trigger_matter_node_snapshot_refresh(force=True, blocking=False)
    return jsonify(success=True, result=result.get("result"), command=args)


@app.route("/nodes/<int:node_id>/air-reboot", methods=["POST"])
def matter_node_air_reboot(node_id: int) -> Any:
    if not _node_supports_air_reboot(node_id):
        return jsonify(success=False, error="air_reboot_not_advertised_by_node"), 400
    if not MATTER_NODE_REBOOT_ENABLE_KEY_B64:
        return jsonify(success=False, error="air_reboot_key_not_configured"), 503

    args = {
        "node_id": node_id,
        "endpoint_id": 0,
        "cluster_id": 51,
        "command_name": "TestEventTrigger",
        "payload": {
            "enableKey": MATTER_NODE_REBOOT_ENABLE_KEY_B64,
            "eventTrigger": MATTER_NODE_REBOOT_EVENT_TRIGGER,
        },
    }
    result = _matter_ws_request("device_command", args)
    if "error_code" in result:
        return jsonify(success=False, error="matter_reboot_command_failed"), 502

    _trigger_matter_node_snapshot_refresh(force=True, blocking=False)
    public_args = {**args, "payload": {"eventTrigger": MATTER_NODE_REBOOT_EVENT_TRIGGER}}
    return jsonify(success=True, result=result.get("result"), command=public_args)


@app.route("/nodes", methods=["GET"])
def matter_node_products() -> Any:
    # Lightweight node -> product map for dashboards; never waits for a snapshot refresh.
    nodes = [
        {
            "node_id": node.get("node_id"),
            "product_id": node.get("product_id"),
            "product_name": node.get("product_name"),
            "endpoint_labels": node.get("endpoint_labels") or {},
        }
        for node in _get_matter_node_snapshot_cached(blocking=False)
        if node.get("node_id") is not None
    ]
    return jsonify(success=True, nodes=nodes, pending=_matter_node_snapshot_pending())


@app.route("/wifi-nodes", methods=["GET"])
def wifi_node_inventory() -> Any:
    snapshot, pending = _matter_nodes_cache.get_nonblocking_snapshot(
        on_error=lambda exc: _set_state(last_error=f"matter_snapshot_refresh_error: {exc}")
    )
    wifi_nodes = [node for node in snapshot if node.get("network_type") == "WiFi"]
    inventory, _ = build_matter_inventory(wifi_nodes)
    return jsonify(success=True, nodes=inventory, pending=pending)


@app.route("/thread-topology", methods=["GET"])
def thread_topology_snapshot() -> Any:
    matter_nodes = _get_matter_node_snapshot_cached(blocking=False)
    matter_snapshot_pending = _matter_node_snapshot_pending()
    thread_diag = _thread_diag_store.snapshot()
    otbr_diag = _fetch_otbr_diag_snapshot(timeout_sec=MATTER_THREAD_DIAG_HTTP_TIMEOUT_SEC)
    topology = build_thread_topology(matter_nodes, thread_diag, otbr_diag)
    return jsonify(
        success=True,
        matter_nodes=matter_nodes,
        matter_snapshot_pending=matter_snapshot_pending,
        thread_diag=thread_diag,
        otbr_diag=otbr_diag,
        topology=topology,
    )


@app.route("/", methods=["GET"])
def root() -> Any:
    return Response(INDEX_HTML, mimetype="text/html")


@app.route("/device-common.css", methods=["GET"])
def device_common_css() -> Any:
    return send_from_directory("/app", "device-common.css", mimetype="text/css")


@app.after_request
def add_no_store_headers(response: Response) -> Response:
    if request.path in _NO_STORE_PATHS or request.path.startswith("/static/"):
        response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
        response.headers["Pragma"] = "no-cache"
        response.headers["Expires"] = "0"
    return response


if __name__ == "__main__":
    _start_collector_once()
    if os.getenv("MATTER_WIFI_AUTO_COMMISSION", "false").lower() == "true":
        threading.Thread(
            target=run_wifi_commissioning,
            args=(
                _matter_command_client,
                os.getenv("MATTER_NODE_SETUP_PIN", ""),
                _stop_event,
                _log,
                lambda: _trigger_matter_node_snapshot_refresh(force=True, blocking=False),
            ),
            name="matter-wifi-commissioning",
            daemon=True,
        ).start()
    app.run(host="0.0.0.0", port=MATTER_APP_PORT)
