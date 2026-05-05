"""Transparent rule-based classification of MCP servers."""

from __future__ import annotations

from typing import Any

from .constants import API_SCORE_THRESHOLD, NATIVE_SCORE_THRESHOLD, HYBRID_BOTH_THRESHOLD


def classify(row: dict[str, Any]) -> dict[str, Any]:
    """Return classification, classification_score, classification_reasons."""
    reasons: list[str] = []

    # ── API-first evidence ──────────────────────────────────────────────
    api_points = 0

    if row.get("has_openapi_file"):
        api_points += 3
        reasons.append("has_openapi_file")
    if row.get("uses_openapi_generation"):
        api_points += 3
        reasons.append("uses_openapi_generation")
    if row.get("has_http_client"):
        api_points += 2
        reasons.append("has_http_client")
    if (row.get("http_call_count") or 0) > 3:
        api_points += 1
        reasons.append("http_call_count>3")
    if row.get("has_web_framework"):
        api_points += 1
        reasons.append("has_web_framework")
    if (row.get("route_count") or 0) > 0:
        api_points += 1
        reasons.append("route_count>0")
    if row.get("route_tool_near_1_to_1"):
        api_points += 2
        reasons.append("route_tool_near_1_to_1")
    if (row.get("double_serialization_score") or 0) > 0.5:
        api_points += 2
        reasons.append("high_double_serialization")

    # ── Native-tool evidence ────────────────────────────────────────────
    native_points = 0

    if (row.get("local_tooling_score") or 0) > 2:
        native_points += 3
        reasons.append("high_local_tooling")
    if not row.get("has_openapi_file"):
        native_points += 1
    if not row.get("has_http_client"):
        native_points += 1
    if not row.get("has_web_framework"):
        native_points += 1
    if (row.get("route_count") or 0) == 0:
        native_points += 1

    # ── Classification decision ─────────────────────────────────────────
    if api_points >= API_SCORE_THRESHOLD and native_points < HYBRID_BOTH_THRESHOLD:
        classification = "API-first"
    elif native_points >= NATIVE_SCORE_THRESHOLD and api_points < HYBRID_BOTH_THRESHOLD:
        classification = "Native-tool"
    elif api_points >= API_SCORE_THRESHOLD and native_points >= HYBRID_BOTH_THRESHOLD:
        classification = "Hybrid"
    else:
        classification = "Unknown"

    return {
        "classification": classification,
        "classification_score": max(api_points, native_points),
        "classification_reasons": "; ".join(reasons),
        "_api_score": api_points,
        "_native_score": native_points,
    }
