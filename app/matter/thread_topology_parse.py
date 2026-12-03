"""Thread topology: normalize and parse Matter node and OTBR diagnostics into observed nodes and edges."""

from __future__ import annotations

from typing import Any


def _normalize_ext(value: Any) -> str | None:
    text = str(value or "").strip().lower()
    if text.startswith("0x"):
        text = text[2:]
    text = "".join(ch for ch in text if ch in "0123456789abcdef")
    if not text or set(text) == {"0"}:
        return None
    return text.zfill(16)[-16:]


def _normalize_rloc(value: Any) -> str | None:
    text = str(value or "").strip().lower()
    if text.startswith("0x"):
        text = text[2:]
    text = "".join(ch for ch in text if ch in "0123456789abcdef")
    return f"0x{text.zfill(4)[-4:]}" if text else None


def _int_value(value: Any) -> int | None:
    try:
        if value is None or value == "":
            return None
        text = str(value).strip()
        if text.lower().startswith("0x"):
            return int(text, 16)
        return int(text)
    except (TypeError, ValueError):
        return None


def _table_rows(parsed_table: Any) -> list[dict[str, str]]:
    if not isinstance(parsed_table, dict):
        return []
    headers = parsed_table.get("headers")
    rows = parsed_table.get("rows")
    if not isinstance(headers, list) or not isinstance(rows, list):
        return []
    result: list[dict[str, str]] = []
    for row in rows:
        if not isinstance(row, list):
            continue
        row_map: dict[str, str] = {}
        for index, header in enumerate(headers):
            if index < len(row):
                row_map[str(header)] = str(row[index])
        result.append(row_map)
    return result


def _find_value(row: dict[str, Any], *names: str) -> Any:
    normalized = {"".join(ch for ch in key.lower() if ch.isalnum()): value for key, value in row.items()}
    for name in names:
        token = "".join(ch for ch in name.lower() if ch.isalnum())
        if token in normalized:
            return normalized[token]
    return None


def _node_key(prefix: str, ext_address: str | None, rloc16: str | None) -> str:
    if ext_address:
        return f"{prefix}:ext:{ext_address}"
    if rloc16:
        return f"{prefix}:rloc:{rloc16}"
    return f"{prefix}:unknown"


def _merge_observed_node(existing: dict[str, Any], incoming: dict[str, Any]) -> dict[str, Any]:
    merged = dict(existing)
    merged["source"] = sorted(set((existing.get("source") or []) + (incoming.get("source") or [])))
    for key in ("node_class", "role", "ext_address", "rloc16", "link_quality_in", "link_quality_out", "average_rssi_dbm", "last_rssi_dbm", "timeout_sec", "age_sec"):
        if merged.get(key) in (None, "") and incoming.get(key) not in (None, ""):
            merged[key] = incoming.get(key)
    if str(merged.get("role") or "").lower() not in {"leader", "router", "child"} and incoming.get("role"):
        merged["role"] = incoming.get("role")
    return merged


def build_matter_inventory(matter_nodes: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    ext_owners: dict[str, set[Any]] = {}
    for node in matter_nodes:
        if not isinstance(node, dict) or not node.get("available"):
            continue
        if str(node.get("network_type") or "") != "Thread":
            continue
        ext_address = _normalize_ext(node.get("ext_address"))
        if ext_address:
            ext_owners.setdefault(ext_address, set()).add(node.get("node_id"))

    ambiguous_ext = {ext for ext, owners in ext_owners.items() if len(owners) > 1}
    normalized_nodes: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []

    for node in matter_nodes:
        if not isinstance(node, dict):
            continue
        ext_address = _normalize_ext(node.get("ext_address"))
        rloc16 = _normalize_rloc(node.get("rloc16"))
        available = bool(node.get("available"))
        is_thread = str(node.get("network_type") or "") == "Thread"
        trusted = bool(ext_address) and not (available and ext_address in ambiguous_ext)
        diagnostics = node.get("thread_diagnostics") if isinstance(node.get("thread_diagnostics"), dict) else {}
        observed_neighbor_exts: set[str] = set()
        observed_neighbor_rlocs: set[str] = set()
        observed_neighbor_links: list[dict[str, Any]] = []
        for table_name in ("neighbor_table", "route_table"):
            for item in diagnostics.get(table_name) or []:
                if not isinstance(item, dict):
                    continue
                item_ext = _normalize_ext(item.get("ext_address"))
                item_rloc = _normalize_rloc(item.get("rloc16"))
                if item_ext:
                    observed_neighbor_exts.add(item_ext)
                if item_rloc:
                    observed_neighbor_rlocs.add(item_rloc)
                if table_name == "neighbor_table" and (item_ext or item_rloc):
                    observed_neighbor_links.append(
                        {
                            "ext_address": item_ext,
                            "rloc16": item_rloc,
                            "link_quality_in": _int_value(item.get("link_quality_in")),
                            "link_quality_out": _int_value(item.get("link_quality_out")),
                            "average_rssi_dbm": _int_value(item.get("average_rssi_dbm")),
                            "last_rssi_dbm": _int_value(item.get("last_rssi_dbm")),
                            "age_sec": _int_value(item.get("age_sec")),
                            "is_child": item.get("is_child"),
                        }
                    )
        record = {
            "node_class": "matter_node",
            "source": ["matter"],
            "matter_node_id": node.get("node_id"),
            "serial_number": node.get("serial_number"),
            "product_name": node.get("product_name"),
            "vendor_name": node.get("vendor_name"),
            "available": available,
            "network_type": node.get("network_type"),
            "standard_controls": node.get("standard_controls") if isinstance(node.get("standard_controls"), list) else [],
            "air_reboot_supported": bool(node.get("air_reboot_supported")),
            "reboot_count": node.get("reboot_count"),
            "uptime_sec": node.get("uptime_sec"),
            "total_operational_hours": node.get("total_operational_hours"),
            "boot_reason": node.get("boot_reason"),
            "boot_reason_label": node.get("boot_reason_label"),
            "diagnostics_observed_at": node.get("diagnostics_observed_at"),
            "estimated_last_boot_at": node.get("estimated_last_boot_at"),
            "role": str(node.get("thread_role") or "").strip().lower() or None,
            "channel": node.get("channel"),
            "ext_address": ext_address if is_thread and trusted else None,
            "rloc16": rloc16 if is_thread and trusted else None,
            "reported_ext_address": ext_address if is_thread else None,
            "reported_rloc16": rloc16 if is_thread else None,
            "address_trusted": trusted if is_thread else None,
            "observed_neighbor_ext_addresses": sorted(observed_neighbor_exts),
            "observed_neighbor_rloc16s": sorted(observed_neighbor_rlocs),
            "observed_neighbor_links": sorted(
                observed_neighbor_links,
                key=lambda item: str(item.get("ext_address") or item.get("rloc16") or ""),
            ),
        }
        if available and ext_address in ambiguous_ext:
            record["address_conflicts"] = ["ext_address"]
            warnings.append(
                {
                    "type": "matter_thread_address_conflict",
                    "matter_node_id": node.get("node_id"),
                    "serial_number": node.get("serial_number"),
                    "ext_address": ext_address,
                    "rloc16": rloc16,
                    "rule": "duplicate_available_matter_ext_address",
                }
            )
        normalized_nodes.append(record)
    return normalized_nodes, warnings


def _parse_otbr(otbr_diag_snapshot: dict[str, Any] | None) -> dict[str, Any]:
    if not isinstance(otbr_diag_snapshot, dict) or not otbr_diag_snapshot.get("available"):
        return {"otbr_node": None, "nodes": [], "edges": []}

    settings = otbr_diag_snapshot.get("settings") or {}
    tables = otbr_diag_snapshot.get("tables") or {}
    meshdiag = otbr_diag_snapshot.get("meshdiag") or {}
    otbr_node = {
        "node_class": "otbr",
        "source": ["otbr"],
        "role": str(settings.get("state") or "").strip().lower() or None,
        "channel": _int_value(settings.get("channel")),
        "pan_id": str(settings.get("panid") or "").strip() or None,
        "ext_address": _normalize_ext(settings.get("extaddr")),
        "rloc16": _normalize_rloc(settings.get("rloc16")),
    }
    nodes_by_key: dict[str, dict[str, Any]] = {}
    edges: list[dict[str, Any]] = []

    def upsert(node: dict[str, Any]) -> dict[str, Any]:
        key = _node_key("otbr", node.get("ext_address"), node.get("rloc16"))
        if key in nodes_by_key:
            nodes_by_key[key] = _merge_observed_node(nodes_by_key[key], node)
        else:
            nodes_by_key[key] = node
        return nodes_by_key[key]

    for row in _table_rows((tables.get("router_table") or {}).get("parsed")):
        router = {
            "node_class": "otbr_router",
            "source": ["otbr"],
            "role": "router",
            "ext_address": _normalize_ext(_find_value(row, "extaddr", "extaddress", "extendedmac")),
            "rloc16": _normalize_rloc(_find_value(row, "rloc16")),
            "link_quality_in": _int_value(_find_value(row, "lqin", "linkqualityin")),
            "link_quality_out": _int_value(_find_value(row, "lqout", "linkqualityout")),
            "average_rssi_dbm": _int_value(_find_value(row, "avgrssi", "averagerssi")),
            "last_rssi_dbm": _int_value(_find_value(row, "lastrssi")),
        }
        if not router["ext_address"] and not router["rloc16"]:
            continue
        if router["rloc16"] == otbr_node["rloc16"] and (
            not router["ext_address"] or router["ext_address"] == otbr_node["ext_address"]
        ):
            continue
        upsert(router)
        edges.append(
            {
                "relation": "neighbor",
                "source": ["otbr"],
                "src_ext_address": otbr_node["ext_address"],
                "src_rloc16": otbr_node["rloc16"],
                "dst_ext_address": router["ext_address"],
                "dst_rloc16": router["rloc16"],
                "confidence": "otbr_exact_observation",
            }
        )

    for row in _table_rows((tables.get("neighbor_table") or {}).get("parsed")):
        role_text = str(_find_value(row, "role") or "").strip().lower()
        role = "child" if role_text == "c" else ("router" if role_text == "r" else None)
        neighbor = {
            "node_class": "otbr_neighbor",
            "source": ["otbr"],
            "role": role,
            "ext_address": _normalize_ext(_find_value(row, "extaddr", "extaddress", "extendedmac")),
            "rloc16": _normalize_rloc(_find_value(row, "rloc16")),
            "average_rssi_dbm": _int_value(_find_value(row, "avgrssi", "averagerssi")),
            "last_rssi_dbm": _int_value(_find_value(row, "lastrssi")),
            "age_sec": _int_value(_find_value(row, "age")),
        }
        if not neighbor["ext_address"] and not neighbor["rloc16"]:
            continue
        observed = upsert(neighbor)
        edges.append(
            {
                "relation": "parent_child" if role == "child" else "neighbor",
                "source": ["otbr"],
                "src_ext_address": otbr_node["ext_address"],
                "src_rloc16": otbr_node["rloc16"],
                "dst_ext_address": observed.get("ext_address"),
                "dst_rloc16": observed.get("rloc16"),
                "average_rssi_dbm": neighbor["average_rssi_dbm"],
                "last_rssi_dbm": neighbor["last_rssi_dbm"],
                "confidence": "otbr_neighbor_table",
            }
        )

    meshdiag_routers = ((meshdiag.get("topology_children") or {}).get("parsed") or {}).get("routers") or []
    routers_by_id: dict[int, dict[str, Any]] = {}
    for row in meshdiag_routers:
        if not isinstance(row, dict):
            continue
        flags = [str(flag).strip().lower() for flag in row.get("flags") or []]
        router = {
            "node_class": "otbr_router",
            "source": ["otbr"],
            "role": "leader" if "leader" in flags else "router",
            "router_id": _int_value(row.get("id")),
            "ext_address": _normalize_ext(row.get("ext_address")),
            "rloc16": _normalize_rloc(row.get("rloc16")),
        }
        is_otbr_self = router["rloc16"] == otbr_node["rloc16"] and (
            not router["ext_address"] or router["ext_address"] == otbr_node["ext_address"]
        )
        if (router["ext_address"] or router["rloc16"]) and not is_otbr_self:
            upsert(router)
        if router["router_id"] is not None:
            routers_by_id[router["router_id"]] = router

    for row in _table_rows((tables.get("child_table") or {}).get("parsed")):
        child = {
            "node_class": "otbr_child",
            "source": ["otbr"],
            "role": "child",
            "ext_address": _normalize_ext(_find_value(row, "extaddr", "extaddress", "extendedmac")),
            "rloc16": _normalize_rloc(_find_value(row, "rloc16")),
            "link_quality_in": _int_value(_find_value(row, "lqin", "linkqualityin")),
            "timeout_sec": _int_value(_find_value(row, "timeout")),
            "age_sec": _int_value(_find_value(row, "age")),
        }
        if child["ext_address"] or child["rloc16"]:
            upsert(child)
            edges.append(
                {
                    "relation": "parent_child",
                    "source": ["otbr"],
                    "src_ext_address": otbr_node["ext_address"],
                    "src_rloc16": otbr_node["rloc16"],
                    "dst_ext_address": child["ext_address"],
                    "dst_rloc16": child["rloc16"],
                    "link_quality_in": child["link_quality_in"],
                    "confidence": "otbr_child_table",
                }
            )

    for row in meshdiag_routers:
        if not isinstance(row, dict):
            continue
        router = routers_by_id.get(_int_value(row.get("id")) or -1)
        if not router:
            continue
        for linked_id in row.get("links") or []:
            linked = routers_by_id.get(_int_value(linked_id) or -1)
            if not linked:
                continue
            edges.append(
                {
                    "relation": "neighbor",
                    "source": ["otbr"],
                    "src_ext_address": router.get("ext_address"),
                    "src_rloc16": router.get("rloc16"),
                    "dst_ext_address": linked.get("ext_address"),
                    "dst_rloc16": linked.get("rloc16"),
                    "confidence": "otbr_meshdiag",
                }
            )
        for child_row in row.get("children") or []:
            if not isinstance(child_row, dict):
                continue
            child_rloc = _normalize_rloc(child_row.get("rloc16"))
            existing_child = next(
                (node for node in nodes_by_key.values() if node.get("role") == "child" and node.get("rloc16") == child_rloc),
                None,
            )
            if not existing_child and child_rloc:
                existing_child = upsert(
                    {
                        "node_class": "otbr_child",
                        "source": ["otbr"],
                        "role": "child",
                        "ext_address": None,
                        "rloc16": child_rloc,
                        "link_quality_in": _int_value(child_row.get("link_quality_in")),
                    }
                )
            if child_rloc:
                edges.append(
                    {
                        "relation": "parent_child",
                        "source": ["otbr"],
                        "src_ext_address": router.get("ext_address"),
                        "src_rloc16": router.get("rloc16"),
                        "dst_ext_address": existing_child.get("ext_address") if existing_child else None,
                        "dst_rloc16": child_rloc,
                        "link_quality_in": _int_value(child_row.get("link_quality_in")),
                        "confidence": "otbr_meshdiag",
                    }
                )

    return {"otbr_node": otbr_node, "nodes": list(nodes_by_key.values()), "edges": edges}


def _summary(node: dict[str, Any] | None, fallback: str = "unknown") -> dict[str, Any]:
    if not isinstance(node, dict):
        return {"label": fallback}
    label = node.get("serial_number") or node.get("candidate_label") or node.get("label") or node.get("ext_address") or node.get("rloc16") or fallback
    if node.get("node_class") == "otbr":
        label = "OTBR / RCP"
    return {
        "label": label,
        "node_class": node.get("node_class"),
        "source": list(node.get("source") or []),
        "matter_node_id": node.get("matter_node_id"),
        "serial_number": node.get("serial_number"),
        "product_name": node.get("product_name"),
        "available": node.get("available"),
        "network_type": node.get("network_type"),
        "standard_controls": node.get("standard_controls") if isinstance(node.get("standard_controls"), list) else [],
        "air_reboot_supported": bool(node.get("air_reboot_supported")),
        "reboot_count": node.get("reboot_count"),
        "uptime_sec": node.get("uptime_sec"),
        "total_operational_hours": node.get("total_operational_hours"),
        "boot_reason": node.get("boot_reason"),
        "boot_reason_label": node.get("boot_reason_label"),
        "diagnostics_observed_at": node.get("diagnostics_observed_at"),
        "estimated_last_boot_at": node.get("estimated_last_boot_at"),
        "role": node.get("role"),
        "ext_address": node.get("ext_address"),
        "rloc16": node.get("rloc16"),
        "matched": bool(node.get("matched")),
        "match_rule": node.get("match_rule"),
        "matched_by": node.get("matched_by"),
        "inferred_match": bool(node.get("inferred_match")),
        "candidate_match": bool(node.get("candidate_match")),
        "candidate_label": node.get("candidate_label"),
        "candidate_matter_node_id": node.get("candidate_matter_node_id"),
        "candidate_serial_number": node.get("candidate_serial_number"),
        "candidate_rule": node.get("candidate_rule"),
    }
