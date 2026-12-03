"""Thread topology: infer parent/child and router-neighbor links that diagnostics do not state directly."""

from __future__ import annotations

from typing import Any

try:
    from .thread_topology_parse import _normalize_ext, _normalize_rloc, _summary
except ImportError:
    from thread_topology_parse import _normalize_ext, _normalize_rloc, _summary


def _endpoint_matches_node(edge: dict[str, Any], prefix: str, node: dict[str, Any] | None) -> bool:
    if not isinstance(node, dict):
        return False
    edge_ext = _normalize_ext(edge.get(f"{prefix}_ext_address"))
    edge_rloc = _normalize_rloc(edge.get(f"{prefix}_rloc16"))
    node_ext = _normalize_ext(node.get("ext_address"))
    node_rloc = _normalize_rloc(node.get("rloc16"))
    if edge_ext and node_ext:
        return edge_ext == node_ext
    if edge_rloc and node_rloc:
        return edge_rloc == node_rloc
    return False


def _upstream_otbr_link(parent: dict[str, Any] | None, otbr_node: dict[str, Any] | None, edges: list[dict[str, Any]]) -> dict[str, Any] | None:
    if not isinstance(parent, dict) or not isinstance(otbr_node, dict):
        return None
    if parent.get("node_class") == "otbr":
        return None
    candidates: list[dict[str, Any]] = []
    for edge in edges:
        if edge.get("relation") != "neighbor":
            continue
        src_is_otbr = _endpoint_matches_node(edge, "src", otbr_node)
        dst_is_otbr = _endpoint_matches_node(edge, "dst", otbr_node)
        src_is_parent = _endpoint_matches_node(edge, "src", parent)
        dst_is_parent = _endpoint_matches_node(edge, "dst", parent)
        if not ((src_is_otbr and dst_is_parent) or (dst_is_otbr and src_is_parent)):
            continue
        candidates.append(edge)
    if not candidates:
        return None
    candidates.sort(
        key=lambda edge: (
            0 if edge.get("last_rssi_dbm") is not None or edge.get("average_rssi_dbm") is not None else 1,
            0 if edge.get("link_quality_in") is not None or edge.get("link_quality_out") is not None else 1,
            0 if edge.get("confidence") == "otbr_neighbor_table" else 1,
        )
    )
    edge = candidates[0]
    return {
        "node": _summary(otbr_node, "OTBR / RCP"),
        "relation": "border_router_neighbor",
        "source": list(edge.get("source") or []),
        "link_quality_in": edge.get("link_quality_in"),
        "link_quality_out": edge.get("link_quality_out"),
        "average_rssi_dbm": edge.get("average_rssi_dbm"),
        "last_rssi_dbm": edge.get("last_rssi_dbm"),
        "confidence": "high",
        "match_rule": "otbr_neighbor_edge_only",
    }

def _is_child_role(node: dict[str, Any]) -> bool:
    role = str(node.get("role") or "").strip().lower()
    return not role or role in {"child", "sleepy-child"}


def _observed_parent_keys(node: dict[str, Any]) -> set[str]:
    keys = {
        f"ext:{_normalize_ext(value)}"
        for value in (node.get("observed_neighbor_ext_addresses") or [])
        if _normalize_ext(value)
    }
    keys.update(
        {
            f"rloc:{_normalize_rloc(value)}"
            for value in (node.get("observed_neighbor_rloc16s") or [])
            if _normalize_rloc(value)
        }
    )
    return keys


def _candidate_label(node: dict[str, Any]) -> str | None:
    return node.get("serial_number") or node.get("ext_address")


def _child_inference_record(
    candidate: dict[str, Any],
    *,
    child_ext: str | None,
    child_rloc: str | None,
    matched_by: str,
) -> dict[str, Any]:
    resolved_ext = child_ext
    # Preserve the trusted Matter identity when OTBR only reports a child RLOC.
    if not resolved_ext and matched_by == "same_rloc_and_parent_neighbor_evidence":
        resolved_ext = _normalize_ext(candidate.get("ext_address"))
    return {
        **candidate,
        "source": ["matter", "otbr"],
        "node_class": "matched_node",
        "role": "child",
        "ext_address": resolved_ext,
        "rloc16": child_rloc,
        "matched": True,
        "matched_by": matched_by,
        "match_rule": matched_by,
        "inferred_match": True,
        "candidate_match": True,
        "candidate_label": _candidate_label(candidate),
        "candidate_matter_node_id": candidate.get("matter_node_id"),
        "candidate_serial_number": candidate.get("serial_number"),
        "candidate_rule": matched_by,
        "matter_ext_address": candidate.get("ext_address"),
        "matter_rloc16": candidate.get("rloc16"),
        "otbr_ext_address": child_ext,
        "otbr_rloc16": child_rloc,
    }


def _parent_keys_from_node(node: dict[str, Any] | None) -> set[str]:
    keys: set[str] = set()
    if not isinstance(node, dict):
        return keys
    ext_address = _normalize_ext(node.get("ext_address"))
    rloc16 = _normalize_rloc(node.get("rloc16"))
    if ext_address:
        keys.add(f"ext:{ext_address}")
    if rloc16:
        keys.add(f"rloc:{rloc16}")
    return keys


def _parent_keys_from_edge(edge: dict[str, Any]) -> set[str]:
    keys: set[str] = set()
    src_ext = _normalize_ext(edge.get("src_ext_address"))
    src_rloc = _normalize_rloc(edge.get("src_rloc16"))
    if src_ext:
        keys.add(f"ext:{src_ext}")
    if src_rloc:
        keys.add(f"rloc:{src_rloc}")
    return keys


def _child_key_from_edge(edge: dict[str, Any]) -> str | None:
    dst_ext = _normalize_ext(edge.get("dst_ext_address"))
    dst_rloc = _normalize_rloc(edge.get("dst_rloc16"))
    if dst_ext:
        return f"ext:{dst_ext}"
    if dst_rloc:
        return f"rloc:{dst_rloc}"
    return None


def _child_key_from_node(node: dict[str, Any]) -> str | None:
    ext_address = _normalize_ext(node.get("ext_address"))
    rloc16 = _normalize_rloc(node.get("rloc16"))
    if ext_address:
        return f"ext:{ext_address}"
    if rloc16:
        return f"rloc:{rloc16}"
    return None


def _infer_child_parent_matches(
    matter_nodes: list[dict[str, Any]],
    otbr_edges: list[dict[str, Any]],
    consumed_matter_exts: set[str],
    consumed_otbr_exts: set[str],
) -> dict[str, dict[str, Any]]:
    # Apply child association rules in strict order:
    # 1. Exact child RLOC under the same observed parent.
    # 2. Single quarantined child under a parent with one unresolved OTBR child.
    # 3. Single trusted residual child under a parent with one unresolved OTBR child.
    matter_by_parent: dict[str, list[dict[str, Any]]] = {}
    trusted_matter_by_parent: dict[str, list[dict[str, Any]]] = {}
    quarantined_matter_by_parent: dict[str, list[dict[str, Any]]] = {}
    trusted_rloc_candidates_by_parent: dict[str, dict[str, list[dict[str, Any]]]] = {}
    trusted_child_keys_by_parent: dict[str, set[str]] = {}
    for node in matter_nodes:
        if not node.get("available") or not _is_child_role(node):
            continue
        node_ext = _normalize_ext(node.get("ext_address"))
        if node_ext and node_ext in consumed_matter_exts:
            continue
        parent_keys = _observed_parent_keys(node)
        for key in parent_keys:
            matter_by_parent.setdefault(key, []).append(node)
            if node.get("address_trusted"):
                trusted_matter_by_parent.setdefault(key, []).append(node)
                node_rloc = _normalize_rloc(node.get("rloc16"))
                if node_rloc:
                    trusted_rloc_candidates_by_parent.setdefault(key, {}).setdefault(node_rloc, []).append(node)
                    trusted_child_keys_by_parent.setdefault(key, set()).add(f"rloc:{node_rloc}")
            else:
                quarantined_matter_by_parent.setdefault(key, []).append(node)

    child_edges_by_parent: dict[str, list[dict[str, Any]]] = {}
    for edge in otbr_edges:
        if edge.get("relation") != "parent_child":
            continue
        child_key = _child_key_from_edge(edge)
        if not child_key:
            continue
        child_ext = _normalize_ext(edge.get("dst_ext_address"))
        if child_ext and child_ext in consumed_otbr_exts:
            continue
        for parent_key in _parent_keys_from_edge(edge):
            child_edges_by_parent.setdefault(parent_key, []).append(edge)

    inferences: dict[str, dict[str, Any]] = {}
    inferred_matter_ids: set[str] = set()

    def infer_once(child_key: str, candidate: dict[str, Any], *, child_ext: str | None, child_rloc: str | None, matched_by: str) -> None:
        matter_id = candidate.get("matter_node_id")
        if matter_id is None or str(matter_id) in inferred_matter_ids or child_key in inferences:
            return
        inferences[child_key] = _child_inference_record(
            candidate,
            child_ext=child_ext,
            child_rloc=child_rloc,
            matched_by=matched_by,
        )
        inferred_matter_ids.add(str(matter_id))

    for parent_key, child_edges in child_edges_by_parent.items():
        for edge in child_edges:
            child_key = _child_key_from_edge(edge)
            child_rloc = _normalize_rloc(edge.get("dst_rloc16"))
            if not child_key or not child_rloc:
                continue
            rloc_candidates = (trusted_rloc_candidates_by_parent.get(parent_key) or {}).get(child_rloc) or []
            if len(rloc_candidates) == 1:
                infer_once(
                    child_key,
                    rloc_candidates[0],
                    child_ext=_normalize_ext(edge.get("dst_ext_address")),
                    child_rloc=child_rloc,
                    matched_by="same_rloc_and_parent_neighbor_evidence",
                )

    for parent_key, child_edges in child_edges_by_parent.items():
        unresolved_edges = [
            edge
            for edge in child_edges
            if (child_key := _child_key_from_edge(edge))
            and child_key not in inferences
            and child_key not in (trusted_child_keys_by_parent.get(parent_key) or set())
        ]
        unresolved_keys = {_child_key_from_edge(edge) for edge in unresolved_edges}
        unresolved_keys.discard(None)
        available_quarantined = [
            node
            for node in (quarantined_matter_by_parent.get(parent_key) or [])
            if str(node.get("matter_node_id")) not in inferred_matter_ids
        ]
        if len(available_quarantined) == 1 and len(unresolved_keys) == 1:
            child_edge = unresolved_edges[0]
            infer_once(
                next(iter(unresolved_keys)),
                available_quarantined[0],
                child_ext=_normalize_ext(child_edge.get("dst_ext_address")),
                child_rloc=_normalize_rloc(child_edge.get("dst_rloc16")),
                matched_by="quarantined_child_parent_evidence",
            )

    for parent_key, child_edges in child_edges_by_parent.items():
        unresolved_edges = [
            edge
            for edge in child_edges
            if (child_key := _child_key_from_edge(edge)) and child_key not in inferences
        ]
        unresolved_keys = {_child_key_from_edge(edge) for edge in unresolved_edges}
        unresolved_keys.discard(None)
        available_trusted = [
            node
            for node in (trusted_matter_by_parent.get(parent_key) or [])
            if str(node.get("matter_node_id")) not in inferred_matter_ids
        ]
        if len(available_trusted) != 1 or len(unresolved_keys) != 1:
            continue
        candidate = available_trusted[0]
        child_key = next(iter(unresolved_keys))
        candidate_key = _child_key_from_node(candidate)
        if not candidate_key or child_key == candidate_key:
            continue
        child_edge = unresolved_edges[0]
        infer_once(
            child_key,
            candidate,
            child_ext=_normalize_ext(child_edge.get("dst_ext_address")),
            child_rloc=_normalize_rloc(child_edge.get("dst_rloc16")),
            matched_by="unique_residual_parent_child",
        )

    return inferences


def _matter_neighbor_link_metrics(parent: dict[str, Any] | None, child: dict[str, Any] | None) -> dict[str, Any] | None:
    if not isinstance(parent, dict) or not isinstance(child, dict):
        return None
    child_ext = _normalize_ext(child.get("ext_address"))
    child_rloc = _normalize_rloc(child.get("rloc16"))
    if not child_ext and not child_rloc:
        return None
    for link in parent.get("observed_neighbor_links") or []:
        if not isinstance(link, dict):
            continue
        link_ext = _normalize_ext(link.get("ext_address"))
        link_rloc = _normalize_rloc(link.get("rloc16"))
        if child_ext and link_ext and child_ext == link_ext:
            return link
        if child_rloc and link_rloc and child_rloc == link_rloc:
            return link
    return None


def _label_for_metrics(node: dict[str, Any] | None, fallback: str) -> str:
    if not isinstance(node, dict):
        return fallback
    return str(node.get("serial_number") or node.get("label") or node.get("ext_address") or node.get("rloc16") or fallback)


def _infer_router_neighbor_set_matches(
    matter_nodes: list[dict[str, Any]],
    otbr_nodes: list[dict[str, Any]],
    otbr_edges: list[dict[str, Any]],
    consumed_matter_exts: set[str],
    consumed_otbr_exts: set[str],
) -> dict[str, dict[str, Any]]:
    router_child_rlocs: dict[str, set[str]] = {}
    router_child_exts: dict[str, set[str]] = {}
    router_upstream_keys: dict[str, set[str]] = {}
    for edge in otbr_edges:
        src_ext = _normalize_ext(edge.get("src_ext_address"))
        src_rloc = _normalize_rloc(edge.get("src_rloc16"))
        dst_ext = _normalize_ext(edge.get("dst_ext_address"))
        dst_rloc = _normalize_rloc(edge.get("dst_rloc16"))
        parent_keys = {key for key in (f"ext:{src_ext}" if src_ext else None, f"rloc:{src_rloc}" if src_rloc else None) if key}
        dst_keys = {key for key in (f"ext:{dst_ext}" if dst_ext else None, f"rloc:{dst_rloc}" if dst_rloc else None) if key}
        if edge.get("relation") == "parent_child":
            for parent_key in parent_keys:
                if dst_rloc:
                    router_child_rlocs.setdefault(parent_key, set()).add(dst_rloc)
                if dst_ext:
                    router_child_exts.setdefault(parent_key, set()).add(dst_ext)
        elif edge.get("relation") == "neighbor":
            for src_key in parent_keys:
                router_upstream_keys.setdefault(src_key, set()).update(dst_keys)
            for dst_key in dst_keys:
                router_upstream_keys.setdefault(dst_key, set()).update(parent_keys)

    inferences: dict[str, dict[str, Any]] = {}
    for otbr_node in otbr_nodes:
        role = str(otbr_node.get("role") or "").strip().lower()
        if role not in {"leader", "router"}:
            continue
        otbr_ext = _normalize_ext(otbr_node.get("ext_address"))
        otbr_rloc = _normalize_rloc(otbr_node.get("rloc16"))
        if otbr_ext and otbr_ext in consumed_otbr_exts:
            continue
        router_keys = {key for key in (f"ext:{otbr_ext}" if otbr_ext else None, f"rloc:{otbr_rloc}" if otbr_rloc else None) if key}
        if not router_keys:
            continue
        child_rlocs = set().union(*(router_child_rlocs.get(key, set()) for key in router_keys))
        child_exts = set().union(*(router_child_exts.get(key, set()) for key in router_keys))
        upstream_keys = set().union(*(router_upstream_keys.get(key, set()) for key in router_keys))
        candidates: list[dict[str, Any]] = []
        for matter_node in matter_nodes:
            matter_id = matter_node.get("matter_node_id")
            matter_ext = _normalize_ext(matter_node.get("ext_address"))
            if matter_ext and matter_ext in consumed_matter_exts:
                continue
            if matter_id is not None and str(matter_id) in inferences:
                continue
            if not matter_node.get("available"):
                continue
            matter_role = str(matter_node.get("role") or "").strip().lower()
            if matter_role not in {"leader", "router", "reed"}:
                continue
            observed_exts = {_normalize_ext(value) for value in (matter_node.get("observed_neighbor_ext_addresses") or [])}
            observed_rlocs = {_normalize_rloc(value) for value in (matter_node.get("observed_neighbor_rloc16s") or [])}
            observed_keys = {f"ext:{value}" for value in observed_exts if value}
            observed_keys.update({f"rloc:{value}" for value in observed_rlocs if value})
            router_seen = bool(router_keys & observed_keys)
            child_overlap = len(child_rlocs & {value for value in observed_rlocs if value}) + len(child_exts & {value for value in observed_exts if value})
            upstream_seen = bool(upstream_keys & observed_keys)
            if router_seen and (child_overlap or upstream_seen):
                candidates.append(matter_node)
        if len(candidates) != 1:
            continue
        candidate = candidates[0]
        matter_id = candidate.get("matter_node_id")
        if matter_id is None:
            continue
        inferences[str(matter_id)] = {
            **candidate,
            "source": ["matter", "otbr"],
            "node_class": "matched_node",
            "role": otbr_node.get("role") or candidate.get("role"),
            "ext_address": otbr_ext,
            "rloc16": otbr_rloc,
            "matched": True,
            "matched_by": "router_neighbor_set_evidence",
            "match_rule": "router_neighbor_set_evidence",
            "inferred_match": True,
            "matter_ext_address": candidate.get("ext_address"),
            "matter_rloc16": candidate.get("rloc16"),
            "otbr_ext_address": otbr_ext,
            "otbr_rloc16": otbr_rloc,
        }
    return inferences
