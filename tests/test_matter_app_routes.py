import unittest
from unittest.mock import patch

from app.matter import matter_app


class MatterAppRouteTests(unittest.TestCase):
    def setUp(self) -> None:
        matter_app._reset_matter_nodes_snapshot_cache()

    def test_ui_static_assets_are_served_with_correct_types_and_no_cache(self):
        client = matter_app.app.test_client()
        response = client.get("/")
        self.assertEqual(response.status_code, 200)
        for name, mimetypes in (("matter.css", {"text/css"}), ("matter.js", {"text/javascript", "application/javascript"})):
            response = client.get(f"/static/{name}")
            self.assertEqual(response.status_code, 200)
            self.assertIn(response.mimetype, mimetypes)
            self.assertIn("no-store", response.headers["Cache-Control"])
            self.assertTrue(response.get_data())
            response.close()
        self.assertEqual(client.get("/static/missing.js").status_code, 404)

    def test_openthread_diag_route_returns_local_proxy_payload(self) -> None:
        diag = {
            "available": True,
            "errors": [],
            "settings": {"state": "leader"},
        }

        with patch.object(matter_app, "_fetch_otbr_diag_snapshot", return_value=diag):
            client = matter_app.app.test_client()
            response = client.get("/openthread/diag")

        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["diag"]["settings"]["state"], "leader")
        self.assertEqual(response.headers.get("Cache-Control"), "no-store, no-cache, must-revalidate, max-age=0")

    def test_topology_route_uses_short_lived_matter_snapshot_cache(self) -> None:
        snapshot = [{"node_id": 7, "serial_number": "BMS-C6Z-5D06E8"}]
        topology = {"nodes": [], "edges": [], "tree": {}, "warnings": []}
        matter_app._matter_nodes_cache.seed(snapshot)

        with (
            patch.object(matter_app, "MATTER_NODE_SNAPSHOT_TTL_SEC", 2.0),
            patch.object(matter_app, "fetch_matter_node_snapshot") as fetch_snapshot,
            patch.object(matter_app._thread_diag_store, "snapshot", return_value={}),
            patch.object(matter_app, "_fetch_otbr_diag_snapshot", return_value={}),
            patch.object(matter_app, "build_thread_topology", return_value=topology),
        ):
            client = matter_app.app.test_client()
            response = client.get("/thread-topology")

        self.assertEqual(response.status_code, 200)
        fetch_snapshot.assert_not_called()
        self.assertEqual(response.get_json()["matter_nodes"], snapshot)

    def test_cold_topology_route_returns_quick_empty_snapshot_while_refresh_starts(self) -> None:
        topology = {"nodes": [], "edges": [], "tree": {}, "warnings": []}

        with (
            patch.object(matter_app, "_get_matter_node_snapshot_cached", return_value=[]),
            patch.object(matter_app, "_matter_node_snapshot_pending", return_value=True),
            patch.object(matter_app._thread_diag_store, "snapshot", return_value={}),
            patch.object(matter_app, "_fetch_otbr_diag_snapshot", return_value={}),
            patch.object(matter_app, "build_thread_topology", return_value=topology) as build_topology,
        ):
            client = matter_app.app.test_client()
            response = client.get("/thread-topology")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()["matter_nodes"], [])
        self.assertTrue(response.get_json()["matter_snapshot_pending"])
        build_topology.assert_called_once()

    def test_nodes_route_returns_product_map_without_blocking(self) -> None:
        snapshot = [
            {"node_id": 3, "product_id": 32776, "product_name": "LILYGO T-Energy-S3", "available": True},
            {"node_id": None, "product_id": 1},
        ]

        with (
            patch.object(matter_app, "_get_matter_node_snapshot_cached", return_value=snapshot) as cached,
            patch.object(matter_app, "_matter_node_snapshot_pending", return_value=False),
        ):
            client = matter_app.app.test_client()
            response = client.get("/nodes")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.get_json()["nodes"],
            [{"node_id": 3, "product_id": 32776, "product_name": "LILYGO T-Energy-S3", "endpoint_labels": {}}],
        )
        cached.assert_called_once_with(blocking=False)

    def test_wifi_inventory_uses_cached_nodes_without_fetching_otbr(self) -> None:
        controls = [{"endpoint_id": 1, "cluster_id": 3, "command_name": "Identify"}]
        snapshot = [
            {"node_id": 3, "network_type": "WiFi", "standard_controls": controls, "available": False},
            {"node_id": 4, "network_type": "Thread", "available": True},
        ]
        with (
            patch.object(matter_app._matter_nodes_cache, "get_nonblocking_snapshot", return_value=(snapshot, False)),
            patch.object(matter_app, "_fetch_otbr_diag_snapshot") as fetch_otbr,
        ):
            response = matter_app.app.test_client().get("/wifi-nodes")

        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertFalse(payload["pending"])
        self.assertEqual([node["matter_node_id"] for node in payload["nodes"]], [3])
        self.assertFalse(payload["nodes"][0]["available"])
        self.assertEqual(payload["nodes"][0]["standard_controls"], controls)
        self.assertIn("no-store", response.headers["Cache-Control"])
        fetch_otbr.assert_not_called()

    def test_wifi_inventory_reports_pending_on_a_cold_cache(self) -> None:
        with patch.object(matter_app._matter_nodes_cache, "get_nonblocking_snapshot", return_value=([], True)):
            response = matter_app.app.test_client().get("/wifi-nodes")

        self.assertEqual(response.get_json(), {"success": True, "nodes": [], "pending": True})

    def test_standard_matter_command_route_proxies_advertised_command(self) -> None:
        with (
            patch.object(matter_app, "_node_supports_standard_command", return_value=True) as supports_command,
            patch.object(matter_app, "_matter_ws_request", return_value={"message_id": "1", "result": None}) as ws_request,
            patch.object(matter_app, "_trigger_matter_node_snapshot_refresh") as trigger_refresh,
        ):
            client = matter_app.app.test_client()
            response = client.post(
                "/nodes/27/commands",
                json={"endpoint_id": 1, "cluster_id": 6, "command_name": "On"},
            )

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.get_json()["success"])
        supports_command.assert_called_once_with(27, 1, 6, "On")
        ws_request.assert_called_once_with(
            "device_command",
            {
                "node_id": 27,
                "endpoint_id": 1,
                "cluster_id": 6,
                "command_name": "On",
                "payload": {},
            },
        )
        trigger_refresh.assert_called_once_with(force=True, blocking=False)

    def test_standard_matter_command_route_rejects_unadvertised_command(self) -> None:
        with patch.object(matter_app, "_node_supports_standard_command", return_value=False):
            client = matter_app.app.test_client()
            response = client.post(
                "/nodes/27/commands",
                json={"endpoint_id": 1, "cluster_id": 6, "command_name": "On"},
            )

        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.get_json()["error"], "command_not_advertised_by_node")

    def test_standard_matter_command_route_rejects_non_standard_command(self) -> None:
        client = matter_app.app.test_client()
        response = client.post(
            "/nodes/27/commands",
            json={"endpoint_id": 1, "cluster_id": 999, "command_name": "VendorThing"},
        )

        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.get_json()["error"], "unsupported_standard_command")

    def test_air_reboot_route_proxies_bms_test_event_trigger(self) -> None:
        configured_key = "AQIDBAUGBwgJCgsMDQ4PEA=="
        with (
            patch.object(matter_app, "MATTER_NODE_REBOOT_ENABLE_KEY_B64", configured_key),
            patch.object(matter_app, "_node_supports_air_reboot", return_value=True) as supports_reboot,
            patch.object(matter_app, "_matter_ws_request", return_value={"message_id": "1", "result": None}) as ws_request,
            patch.object(matter_app, "_trigger_matter_node_snapshot_refresh") as trigger_refresh,
        ):
            client = matter_app.app.test_client()
            response = client.post("/nodes/4/air-reboot")

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.get_json()["success"])
        self.assertEqual(response.get_json()["command"]["payload"], {
            "eventTrigger": matter_app.MATTER_NODE_REBOOT_EVENT_TRIGGER,
        })
        self.assertNotIn(configured_key, response.get_data(as_text=True))
        supports_reboot.assert_called_once_with(4)
        ws_request.assert_called_once_with(
            "device_command",
            {
                "node_id": 4,
                "endpoint_id": 0,
                "cluster_id": 51,
                "command_name": "TestEventTrigger",
                "payload": {
                    "enableKey": configured_key,
                    "eventTrigger": matter_app.MATTER_NODE_REBOOT_EVENT_TRIGGER,
                },
            },
        )
        trigger_refresh.assert_called_once_with(force=True, blocking=False)

    def test_air_reboot_requires_configured_key(self) -> None:
        with (
            patch.object(matter_app, "MATTER_NODE_REBOOT_ENABLE_KEY_B64", ""),
            patch.object(matter_app, "_node_supports_air_reboot", return_value=True),
            patch.object(matter_app, "_matter_ws_request") as ws_request,
        ):
            response = matter_app.app.test_client().post("/nodes/4/air-reboot")

        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.get_json()["error"], "air_reboot_key_not_configured")
        ws_request.assert_not_called()

    def test_air_reboot_does_not_return_upstream_error_details(self) -> None:
        with (
            patch.object(matter_app, "MATTER_NODE_REBOOT_ENABLE_KEY_B64", "test-key"),
            patch.object(matter_app, "_node_supports_air_reboot", return_value=True),
            patch.object(matter_app, "_matter_ws_request", return_value={
                "error_code": 400,
                "details": "device_command payload included test-key",
            }),
        ):
            response = matter_app.app.test_client().post("/nodes/4/air-reboot")

        self.assertEqual(response.status_code, 502)
        self.assertEqual(response.get_json(), {"success": False, "error": "matter_reboot_command_failed"})

    def test_air_reboot_route_rejects_unadvertised_node(self) -> None:
        with patch.object(matter_app, "_node_supports_air_reboot", return_value=False):
            client = matter_app.app.test_client()
            response = client.post("/nodes/4/air-reboot")

        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.get_json()["error"], "air_reboot_not_advertised_by_node")

    def test_matter_server_restart_requires_host_script(self) -> None:
        client = matter_app.app.test_client()
        response = client.post("/control/matter-server/restart")

        self.assertEqual(response.status_code, 400)
        payload = response.get_json()
        self.assertEqual(payload["error"], "host_restart_required")
        self.assertIn("./scripts/restart-matter-server.sh", payload["details"])


if __name__ == "__main__":
    unittest.main()
