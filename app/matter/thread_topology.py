"""Thread topology: combine parsed diagnostics and inferred links into the UI topology payload.

Parsing lives in `thread_topology_parse.py`, link inference in `thread_topology_infer.py`.
"""

from __future__ import annotations

from typing import Any

try:
    from .thread_topology_parse import _parse_otbr, _summary, build_matter_inventory
    from .thread_topology_infer import (
        _child_key_from_edge,
        _child_key_from_node,
        _endpoint_matches_node,
        _infer_child_parent_matches,
        _infer_router_neighbor_set_matches,
        _label_for_metrics,
        _matter_neighbor_link_metrics,
        _upstream_otbr_link,
    )
except ImportError:
    from thread_topology_parse import _parse_otbr, _summary, build_matter_inventory
    from thread_topology_infer import (
        _child_key_from_edge,
        _child_key_from_node,
        _endpoint_matches_node,
        _infer_child_parent_matches,
        _infer_router_neighbor_set_matches,
        _label_for_metrics,
        _matter_neighbor_link_metrics,
        _upstream_otbr_link,
    )


def build_thread_topology(
    matter_nodes: list[dict[str, Any]],
    thread_diag_snapshot: dict[str, Any],
    otbr_diag_snapshot: dict[str, Any] | None = None,
) -> dict[str, Any]:
    del thread_diag_snapshot  # The topology model is built from Matter Server inventory plus OTBR diagnostics.
    matter, warnings = build_matter_inventory(matter_nodes)
    otbr = _parse_otbr(otbr_diag_snapshot)
    matter_by_ext = {node["ext_address"]: node for node in matter if node.get("ext_address") and node.get("address_trusted")}
    otbr_by_ext = {node["ext_address"]: node for node in otbr["nodes"] if node.get("ext_address")}
    merged_nodes: list[dict[str, Any]] = []
    consumed_matter_exts: set[str] = set()
    consumed_otbr_exts: set[str] = set()

    for ext_address in sorted(set(matter_by_ext) & set(otbr_by_ext)):
        matter_node = matter_by_ext[ext_address]
        otbr_node = otbr_by_ext[ext_address]
        merged_nodes.append(
            {
                **matter_node,
                "source": ["matter", "otbr"],
                "node_class": "matched_node",
                "role": otbr_node.get("role") or matter_node.get("role"),
                "rloc16": otbr_node.get("rloc16") or matter_node.get("rloc16"),
                "matched": True,
                "match_rule": "exact_ext_address",
            }
        )
        consumed_matter_exts.add(ext_address)
        consumed_otbr_exts.add(ext_address)

    for node in matter:
        if node.get("ext_address") in consumed_matter_exts:
            continue
        merged_nodes.append({**node, "matched": False})
        if node.get("available") and node.get("network_type") == "Thread" and node.get("address_trusted") and node.get("ext_address"):
            warnings.append(
                {
                    "type": "matter_node_unmatched_in_otbr",
                    "matter_node_id": node.get("matter_node_id"),
                    "serial_number": node.get("serial_number"),
                    "ext_address": node.get("ext_address"),
                    "rule": "no_exact_otbr_ext_match",
                }
            )

    for node in otbr["nodes"]:
        if node.get("ext_address") in consumed_otbr_exts:
            continue
        merged_nodes.append({**node, "matched": False})
        if node.get("ext_address"):
            warnings.append(
                {
                    "type": "otbr_node_unmatched_in_matter",
                    "ext_address": node.get("ext_address"),
                    "rloc16": node.get("rloc16"),
                    "role": node.get("role"),
                    "rule": "no_exact_matter_ext_match",
                }
            )

    inferred_nodes_by_matter_id: dict[str, dict[str, Any]] = _infer_router_neighbor_set_matches(
        matter,
        otbr.get("nodes") or [],
        otbr["edges"],
        consumed_matter_exts,
        consumed_otbr_exts,
    )
    child_inferences_by_key = _infer_child_parent_matches(
        matter,
        otbr["edges"],
        consumed_matter_exts,
        consumed_otbr_exts,
    )
    for inferred_node in child_inferences_by_key.values():
        matter_id = inferred_node.get("matter_node_id")
        if matter_id is None:
            continue
        inferred_nodes_by_matter_id[str(matter_id)] = inferred_node

    inferred_matter_ids = set(inferred_nodes_by_matter_id)
    inferred_child_keys: set[str] = set(child_inferences_by_key)
    for inferred_node in inferred_nodes_by_matter_id.values():
        inferred_key = _child_key_from_node(inferred_node)
        if inferred_key:
            inferred_child_keys.add(inferred_key)

    node_by_ext = {node.get("ext_address"): node for node in merged_nodes if node.get("ext_address")}
    node_by_rloc = {node.get("rloc16"): node for node in merged_nodes if node.get("rloc16") and not node.get("ext_address")}
    for inferred_node in inferred_nodes_by_matter_id.values():
        if inferred_node.get("ext_address"):
            node_by_ext[inferred_node.get("ext_address")] = inferred_node
        elif inferred_node.get("rloc16"):
            node_by_rloc[inferred_node.get("rloc16")] = inferred_node
    groups_by_parent: dict[str, dict[str, Any]] = {}
    for edge in otbr["edges"]:
        if edge.get("relation") != "parent_child":
            continue
        parent = None
        if otbr.get("otbr_node") and edge.get("src_ext_address") == otbr["otbr_node"].get("ext_address"):
            parent = otbr["otbr_node"]
        if not parent:
            parent = node_by_ext.get(edge.get("src_ext_address")) or node_by_rloc.get(edge.get("src_rloc16"))
        child = node_by_ext.get(edge.get("dst_ext_address")) or node_by_rloc.get(edge.get("dst_rloc16"))
        child_key = _child_key_from_edge(edge)
        inferred_child = child_inferences_by_key.get(child_key or "")
        if child and inferred_child and not child.get("matched"):
            child = {**child, "otbr_ext_address": child.get("ext_address"), "otbr_rloc16": child.get("rloc16"), **inferred_child}
        elif inferred_child:
            child = inferred_child
        parent_key = edge.get("src_ext_address") or edge.get("src_rloc16") or "unknown"
        group = groups_by_parent.setdefault(
            parent_key,
            {"parent": _summary(parent, str(parent_key)), "children": [], "_seen": set(), "_parent_node": parent},
        )
        relation_child_key = edge.get("dst_ext_address") or edge.get("dst_rloc16") or "unknown"
        entry = {
            "relation": "parent_child",
            "source": list(edge.get("source") or []),
            "confidence": edge.get("confidence"),
            "link_quality_in": edge.get("link_quality_in"),
            "link_quality_out": edge.get("link_quality_out"),
            "average_rssi_dbm": edge.get("average_rssi_dbm"),
            "last_rssi_dbm": edge.get("last_rssi_dbm"),
            "child": _summary(child, str(child_key)),
        }
        matter_link_metrics = _matter_neighbor_link_metrics(parent, child)
        if matter_link_metrics:
            entry["source"] = sorted(set(entry["source"] + ["matter"]))
            entry["rssi_source"] = "matter_neighbor_table"
            entry["rssi_observer_label"] = _label_for_metrics(parent, "parent")
            entry["rssi_target_label"] = _label_for_metrics(child, "child")
            for field in ("link_quality_in", "link_quality_out", "average_rssi_dbm", "last_rssi_dbm", "age_sec"):
                if entry.get(field) in (None, "") and matter_link_metrics.get(field) not in (None, ""):
                    entry[field] = matter_link_metrics.get(field)
        if relation_child_key in group["_seen"]:
            existing = next(
                (item for item in group["children"] if (item.get("child") or {}).get("ext_address") == edge.get("dst_ext_address") or (item.get("child") or {}).get("rloc16") == edge.get("dst_rloc16")),
                None,
            )
            if existing:
                existing["source"] = sorted(set((existing.get("source") or []) + entry["source"]))
                for field in ("link_quality_in", "link_quality_out", "average_rssi_dbm", "last_rssi_dbm", "age_sec", "rssi_source", "rssi_observer_label", "rssi_target_label", "confidence"):
                    if existing.get(field) in (None, "") and entry.get(field) not in (None, ""):
                        existing[field] = entry.get(field)
            continue
        group["_seen"].add(relation_child_key)
        group["children"].append(entry)

    otbr_node = otbr.get("otbr_node")
    if isinstance(otbr_node, dict):
        for edge in otbr["edges"]:
            if edge.get("relation") != "neighbor":
                continue
            src_is_otbr = _endpoint_matches_node(edge, "src", otbr_node)
            dst_is_otbr = _endpoint_matches_node(edge, "dst", otbr_node)
            if not (src_is_otbr or dst_is_otbr):
                continue
            neighbor_ext = edge.get("dst_ext_address") if src_is_otbr else edge.get("src_ext_address")
            neighbor_rloc = edge.get("dst_rloc16") if src_is_otbr else edge.get("src_rloc16")
            neighbor = node_by_ext.get(neighbor_ext) or node_by_rloc.get(neighbor_rloc)
            if not isinstance(neighbor, dict):
                continue
            role = str(neighbor.get("role") or "").strip().lower()
            if role not in {"leader", "router"}:
                continue
            neighbor_parent_key = neighbor.get("ext_address") or neighbor.get("rloc16")
            if neighbor_parent_key and neighbor_parent_key in groups_by_parent:
                continue
            parent_key = otbr_node.get("ext_address") or otbr_node.get("rloc16") or "otbr"
            group = groups_by_parent.setdefault(
                parent_key,
                {"parent": _summary(otbr_node, "OTBR / RCP"), "children": [], "_seen": set(), "_parent_node": otbr_node},
            )
            relation_child_key = neighbor.get("ext_address") or neighbor.get("rloc16") or "unknown"
            if relation_child_key in group["_seen"]:
                existing = next(
                    (
                        item
                        for item in group["children"]
                        if (item.get("child") or {}).get("ext_address") == neighbor.get("ext_address")
                        or (item.get("child") or {}).get("rloc16") == neighbor.get("rloc16")
                    ),
                    None,
                )
                if existing:
                    existing["source"] = sorted(set((existing.get("source") or []) + list(edge.get("source") or [])))
                    for field in ("link_quality_in", "link_quality_out", "average_rssi_dbm", "last_rssi_dbm", "confidence"):
                        if existing.get(field) in (None, "") and edge.get(field) not in (None, ""):
                            existing[field] = edge.get(field)
                continue
            group["_seen"].add(relation_child_key)
            group["children"].append(
                {
                    "relation": "neighbor",
                    "source": list(edge.get("source") or []),
                    "confidence": edge.get("confidence"),
                    "link_quality_in": edge.get("link_quality_in"),
                    "link_quality_out": edge.get("link_quality_out"),
                    "average_rssi_dbm": edge.get("average_rssi_dbm"),
                    "last_rssi_dbm": edge.get("last_rssi_dbm"),
                    "child": _summary(neighbor, str(relation_child_key)),
                }
            )

    groups = list(groups_by_parent.values())
    for group in groups:
        upstream = _upstream_otbr_link(group.get("_parent_node"), otbr.get("otbr_node"), otbr["edges"])
        if upstream:
            group["upstream"] = upstream
        group.pop("_seen", None)
        group.pop("_parent_node", None)
        group["children"].sort(key=lambda item: str((item.get("child") or {}).get("label") or ""))
    groups.sort(key=lambda item: str((item.get("parent") or {}).get("label") or ""))
    filtered_warnings = []
    for warning in warnings:
        if warning.get("type") == "matter_node_unmatched_in_otbr" and str(warning.get("matter_node_id")) in inferred_matter_ids:
            continue
        if warning.get("type") == "otbr_node_unmatched_in_matter":
            warning_key = _child_key_from_edge(
                {
                    "dst_ext_address": warning.get("ext_address"),
                    "dst_rloc16": warning.get("rloc16"),
                }
            )
            if warning_key in inferred_child_keys:
                continue
        filtered_warnings.append(warning)

    resolved_nodes: list[dict[str, Any]] = []
    for node in merged_nodes:
        matter_id = node.get("matter_node_id")
        if matter_id is not None and str(matter_id) in inferred_matter_ids:
            continue
        node_child_key = _child_key_from_node(node)
        if node_child_key and node_child_key in inferred_child_keys:
            continue
        resolved_nodes.append(node)
    resolved_nodes.extend(inferred_nodes_by_matter_id.values())
    sorted_nodes = sorted(
        resolved_nodes,
        key=lambda node: (0 if node.get("matched") else 1, str(node.get("serial_number") or node.get("ext_address") or node.get("rloc16") or "")),
    )

    return {
        "version": 2,
        "rules": [
            "ext_address is identity",
            "rloc16 is locator only",
            "duplicate available Matter ext_address is quarantined",
            "rloc-only OTBR children match only with unique Matter parent-neighbor evidence",
        ],
        "nodes": sorted_nodes,
        "edges": otbr["edges"],
        "tree": {"groups": groups, "parent_count": len(groups), "relation_count": sum(len(group.get("children") or []) for group in groups)},
        "warnings": filtered_warnings,
        "matter_inventory": matter,
        "observed_topology": {"otbr": otbr.get("otbr_node"), "nodes": otbr.get("nodes") or []},
        "counters": {
            "matter_nodes": len(matter),
            "available_matter_nodes": sum(1 for node in matter if node.get("available")),
            "trusted_matter_addresses": sum(1 for node in matter if node.get("address_trusted")),
            "otbr_nodes": len(otbr.get("nodes") or []) + (1 if otbr.get("otbr_node") else 0),
            "matched_nodes": sum(1 for node in sorted_nodes if node.get("matched")),
            "warnings": len(filtered_warnings),
            "tree_parents": len(groups),
            "tree_relations": sum(len(group.get("children") or []) for group in groups),
        },
    }
