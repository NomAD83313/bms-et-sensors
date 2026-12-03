import os
from pathlib import Path

from flask import Flask, jsonify, render_template_string

try:
    from .host import AP_INTERFACE, build_ap_snapshot, set_ap_state
except ImportError:
    from host import AP_INTERFACE, build_ap_snapshot, set_ap_state


AP_UI_PORT = int(os.getenv("AP_UI_PORT", "3070"))


def _load_common_css() -> str:
    base_dir = Path(__file__).resolve().parent
    candidates = (
        base_dir / "static" / "device-common.css",
        base_dir / "device-common.css",
        base_dir.parent / "shared" / "device-common.css",
        Path("/app/static/device-common.css"),
        Path("/app/device-common.css"),
    )
    for path in candidates:
        if path.exists():
            return path.read_text(encoding="utf-8")
    return ""


COMMON_CSS = _load_common_css()

app = Flask(__name__)


@app.after_request
def add_no_store_headers(response):
    response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
    response.headers["Pragma"] = "no-cache"
    response.headers["Expires"] = "0"
    return response


PAGE_TEMPLATE = Path(__file__).with_name("ui.html").read_text(encoding="utf-8")


@app.get("/")
def index():
    return render_template_string(PAGE_TEMPLATE, common_css=COMMON_CSS, interface_name=AP_INTERFACE)


@app.get("/health")
def health():
    snapshot = build_ap_snapshot()
    return jsonify(
        {
            "status": "ok",
            "service": "ap-control",
            "ap_status": snapshot["status"],
            "active": snapshot["active"],
            "client_count": snapshot["client_count"],
            "interface": snapshot["interface"],
            "profile_name": snapshot["profile_name"],
        }
    )


@app.get("/api/status")
def api_status():
    return jsonify(build_ap_snapshot())


@app.post("/api/control/<action>")
def api_control(action: str):
    ok, message = set_ap_state(action)
    status_code = 200 if ok else 400
    return jsonify({"ok": ok, "message": message, "action": action}), status_code


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=AP_UI_PORT)
