# =====================================
# Turn PenAI results into tool results for the model
# - Each agent response is filtered to the fields the user needs (ids, flags and internal fields are left out)
# - A response without a formatter (e.g. analyze agent) is sent as PenAI returns it
# =====================================

import logging
from collections import Counter
from collections.abc import Callable
from typing import Any
from urllib.parse import quote

import constants
from config import app_settings, penai_conn_settings
from penai_mcp import prompt
from schemas.penai import QueryResult

logger = logging.getLogger(__name__)


# ---------------- Agent formats --------------------
def format_optimax_response(response: dict[str, Any]) -> dict[str, Any]:
    """
    One result per equipment + case.
    {"optimax_data": [{"equipment_name": "F-6", "cases": [{"case_name": "Max feed", "health_score": 80, ...}]}]}
    -> {"results": [{"equipment": "F-6", "case": "Max feed", "health": 80, "performance": [...], ...}]}
    """
    results = []
    for equipment in response["optimax_data"]:
        for case in equipment.get("cases") or []:
            result = {
                "equipment": equipment.get("equipment_name"),
                "last_run_time": equipment.get("last_run_time"),
                "case": case.get("case_name"),
            }
            # PenAI could not process this case
            if case.get("error"):
                results.append({**result, "error": case["error"]})
                continue

            result["health"] = case.get("health_score")
            result["performance"] = [
                {
                    "tag": tag.get("alias"),
                    "description": tag.get("description"),
                    "uom": tag.get("uom"),
                    "current": tag.get("current"),
                    # -9999 = no historical best
                    "historical_best": constants.NO_VALUE_TEXT if tag.get("historical_best") == constants.NO_VALUE else tag.get("historical_best"),
                    "potential": constants.NO_VALUE_TEXT if tag.get("current_potential") == constants.NO_VALUE else tag.get("current_potential"),
                    "color": tag.get("color"),
                }
                for tag in case.get("performance_tag_summary") or []
            ]
            for reco_key in ("recommendations", "bottleneck_recommendations"):
                result[reco_key] = [
                    {"message": reco.get("message"), "priority": reco.get("priority"), "tag": reco.get("tag")}
                    for reco in case.get(reco_key) or []
                ]
            result["result_tags"] = [
                {
                    "tag": tag.get("alias"),
                    "description": tag.get("description"),
                    "uom": tag.get("UOM"),
                    "current": tag.get("current"),
                    "historical_best": constants.NO_VALUE_TEXT if tag.get("historical_best") == constants.NO_VALUE else tag.get("historical_best"),
                    "delta": constants.NO_VALUE_TEXT if tag.get("delta") == constants.NO_VALUE else tag.get("delta"),
                    "color": tag.get("color"),
                }
                for tag in case.get("result_tags") or []
            ]
            result["bottleneck_tags"] = [
                {
                    "tag": tag.get("alias"),
                    "description": tag.get("description"),
                    "uom": tag.get("UOM"),
                    "current": tag.get("current"),
                    "color": tag.get("color"),
                }
                for tag in case.get("bottleneck_tags") or []
            ]
            results.append(result)
    return {"results": results}


def format_health_response(response: dict[str, Any]) -> dict[str, Any]:
    """
    Asset health ("health_data") and asset summary ("kpi_data").
    plant / asset type / global -> {"plant": "Ethylene Plant", "health": 84, "equipment": [<equipment>, ...]}
    equipment                   -> {"equipment": "CM-204", "health": 60, "contributors": [<contributor>, ...]}
    contributor -> {"name": "Suction Pressure", "value": 74, "uom": "psig", "status": "green (normal)", "unit_values": {"SI": {...}, ...}}
    """
    results = []
    for item in response["health_data"] if "health_data" in response else response["kpi_data"]:
        is_equipment = "equipment_name" in item
        equipment_results = []
        for equipment in [item] if is_equipment else item.get("contributors") or []:
            contributors = []
            # PenAI puts the tags under "contributors" for an equipment question, under "alias" inside a plant / asset type
            for tag in equipment.get("contributors" if is_equipment else "alias") or []:
                # {"Default": {"value": 74, "uom": "psig"}, "SI": {...}, "CGS": {...}, "US / FPS": {...}}
                unit_values = {unit["unit_system"]: {"value": unit["value"], "uom": unit["uom"]} for unit in tag.get("unit_values") or []}
                # Default is the unit shown in the PenAI UI; current_value / uom of PenAI are in SI
                shown_value = unit_values.get("Default", {"value": tag.get("current_value"), "uom": tag.get("uom")})
                contributors.append({
                    "name": tag.get("description") or tag.get("tag"),
                    "value": shown_value["value"],
                    "uom": shown_value["uom"],
                    "status": constants.ALERT_TO_STATUS.get(str(tag.get("alert"))),
                    "unit_values": unit_values,
                })
            equipment_result = {
                "equipment": equipment.get("equipment_name"),
                "plant": equipment.get("plant_name"),
                "health": equipment.get("health", equipment.get("health_index")),
                "last_run_time": equipment.get("last_run_time"),
                "contributors": contributors,
            }
            # Only asset health leaves out the contributors at 100%, asset summary does not
            if "health_data" in response and not contributors and (equipment_result["health"] or 0) >= 100:
                equipment_result["note"] = constants.FULL_HEALTH_NOTE
            # e.g. the asked equipment was not found and another one was used
            if equipment.get("warning"):
                equipment_result["warning"] = equipment["warning"]
            equipment_results.append(equipment_result)

        if is_equipment:
            results.extend(equipment_results)
            continue
        group = {"plant": item.get("plant_name"), "asset_type": item.get("template_name"), "warning": item.get("warning")}
        result = {
            **{key: value for key, value in group.items() if value},
            "health": item.get("health", item.get("health_index")),
            "equipment": equipment_results,
        }
        # Plant / global health is cut to the lowest-health equipment; asset type health and asset summary are complete
        if "health_data" in response and not item.get("template_name") and len(equipment_results) >= app_settings.APP.PLANT_HEALTH_EQUIPMENT_COUNT:
            result["note"] = constants.PARTIAL_LIST_NOTE.format(count=len(equipment_results))
        results.append(result)
    return {"results": results}


def format_alert_response(response: dict[str, Any]) -> dict[str, Any]:
    """
    Alerts of the plant or of one equipment (PenAI sends the trend only for equipment questions).
    {"alerts": [{"CM-102": {"equipment_id": 16, "alias": [{"tag": "T1", "severity": "H", "anomaly_name": "drift", ...}]}}]}
    -> {"alert_counts": {"total": 1, "drift": 1}, "results": [{"equipment": "CM-102", "alerts": [{"alias": "T1", "breach": "high", ...}]}]}
    """
    alert_counts = {"total": 0}
    results = []
    for equipment_alerts in response["alerts"]:
        for equipment_name, equipment in equipment_alerts.items():
            alerts = []
            for tag in equipment.get("alias") or []:
                alert_type = tag.get("anomaly_name") or "na"
                alert_counts["total"] += 1
                alert_counts[alert_type] = alert_counts.get(alert_type, 0) + 1
                alert = {
                    "alias": tag.get("tag"),
                    "description": tag.get("description"),
                    "uom": tag.get("uom"),
                    "value": tag.get("current_value"),
                    "min": tag.get("dynamic_min"),
                    "max": tag.get("dynamic_max"),
                    "breach": constants.SEVERITY_TO_BREACH.get(tag.get("severity")),
                    "alert": tag.get("anomaly_name"),
                }
                # Every trend point is kept; column names are sent once instead of on every point
                trend = tag.get("trend") or []
                if trend:
                    columns = list(dict.fromkeys(key for point in trend for key in point))
                    alert["trend"] = {"columns": columns, "rows": [[point.get(column) for column in columns] for point in trend]}
                alerts.append(alert)
            # Counted here so Claude does not have to count the tags
            results.append({
                "equipment": equipment_name,
                "last_run_time": equipment.get("last_run_time"),
                "alert_count": len(alerts),
                "breach_counts": dict(Counter(alert["breach"] or "na" for alert in alerts)),
                "type_counts": dict(Counter(alert["alert"] or "na" for alert in alerts)),
                "alerts": alerts,
            })
    return {"alert_counts": alert_counts, "results": results}


def format_apc_response(response: dict[str, Any]) -> dict[str, Any]:
    """
    APC controllers. Each controller only has the sections PenAI sent for that question:
    plant                -> {"plant_health": 78, "plant_on_time": 98, "results": [{"controller": "H-101", "health": 77, ...}]}
    controller / mv / cv -> + "kpis": [{"name": "CAI", "value": 90.3, "color": "..."}], "recommendations": ["..."]
    external target      -> + "external_targets_not_achieved": [{"tag": "...", "description": "...", "uom": "..."}]
    """
    results = []
    for controller in response["controllers"]:
        result = {
            "controller": controller.get("controller_name"),
            "controller_status": controller.get("controller_status"),
            "last_run_time": controller.get("last_run_time"),
        }
        if "health" in controller:
            result["health"] = controller["health"]
            result["health_color"] = controller.get("health_color")
        if "kpi_value" in controller:
            kpi_colors = controller.get("kpi_color") or {}
            result["kpis"] = [
                {"name": constants.APC_KPI_NAMES.get(kpi, kpi), "value": value, "color": kpi_colors.get(kpi)}
                for kpi, value in (controller["kpi_value"] or {}).items()
            ]
        if "recos" in controller:
            result["recommendations"] = controller["recos"]
        if "external_target_tags" in controller:
            result["external_targets_not_achieved"] = [
                {"tag": tag.get("alias"), "description": tag.get("description"), "uom": tag.get("uom")}
                for tag in controller["external_target_tags"] or []
            ]
        results.append(result)

    plant_fields = {key: response[key] for key in ("plant_health", "plant_on_time") if key in response}
    return {**plant_fields, "results": results}


def format_tag_response(response: dict[str, Any]) -> dict[str, Any]:
    """
    Tag details, tags grouped by equipment.
    {"tag_data": [{"equipment_name": "CM-204", "tag_name": "CI-104B", "min": 50, "max": 450, "alarm_low": 100, ...}]}
    -> {"results": [{"equipment": "CM-204", "asset_type": "Compressor", "tags": [{"tag": "CI-104B", "operating": {"min": 50, "max": 450}, ...}]}]}
    Asked custom group not configured -> "available_custom_groups" instead of "tags".
    """
    results_by_equipment: dict[Any, dict[str, Any]] = {}
    for tag in response["tag_data"]:
        equipment = results_by_equipment.setdefault(
            (tag.get("equipment_id"), tag.get("equipment_name")),
            {"equipment": tag.get("equipment_name"), "asset_type": tag.get("asset_type")},
        )
        # e.g. the tag is not configured for the asked equipment but was found in this one
        if tag.get("warning"):
            equipment["warning"] = tag["warning"]
        if "tag_name" not in tag:
            equipment["available_custom_groups"] = tag.get("custom_group") or []
            continue
        equipment.setdefault("tags", []).append({
            "tag": tag["tag_name"],
            "description": tag.get("description"),
            "uom": tag.get("uom"),
            "custom_group": tag.get("custom_group") or [],
            "operating": {"min": tag.get("min"), "max": tag.get("max")},
            "alarm": {"low": tag.get("alarm_low"), "high": tag.get("alarm_high")},
            "design": {"low": tag.get("industry_design_low"), "high": tag.get("industry_design_high")},
            "plot": {"low": tag.get("plot_low"), "high": tag.get("plot_high")},
        })
    return {"results": list(results_by_equipment.values())}


def format_dashboard_response(response: dict[str, Any]) -> dict[str, Any]:
    """
    DashX reports, notifications grouped by notification name.
    {"dashboard_data": [{"name": "Energy", "url": ["..."], "notifications": [{"notification_name": "CGC", "message": "..."}], "reco": []}]}
    -> {"results": [{"dashboard": "Energy", "report_url": ["..."], "notifications": [{"name": "CGC", "count": 1, "items": [...]}], ...}]}
    """
    results = []
    for dashboard in response["dashboard_data"]:
        items_by_name: dict[Any, list] = {}
        for notification in dashboard.get("notifications") or []:
            items_by_name.setdefault(notification.get("notification_name"), []).append({
                "message": notification.get("message"),
                "tag": notification.get("tag_name"),
                "type": notification.get("type"),
                "timestamp": notification.get("timestamp"),
            })
        # "#/plant-details/dash-x/..." -> "https://<host>/#/plant-details/dash-x/..." (a full url is kept as it is)
        report_urls = [
            f"{penai_conn_settings.INGENEROX_BASE_URL}/{url.lstrip('/')}"
            if penai_conn_settings.INGENEROX_BASE_URL and not url.startswith(("http://", "https://")) else url
            for url in dashboard.get("url") or [] if url
        ]
        result = {
            "dashboard": dashboard.get("name"),
            "report_url": report_urls,
            "page": dashboard.get("page_name"),
            "category": dashboard.get("category"),
            "template": dashboard.get("template_name"),
            "plant": dashboard.get("plant_name"),
            "last_run_time": dashboard.get("last_run_time"),
            # Set when the user asked for a past date
            "historical_timestamp": dashboard.get("historical_timestamp"),
            "notes": dashboard.get("notes") or [],
            "notifications": [{"name": name, "count": len(items), "items": items} for name, items in items_by_name.items()],
            "recommendations": [
                {
                    "message": reco.get("message"),
                    "priority": reco.get("priority"),
                    "equipment": reco.get("equipment_name"),
                    "case": reco.get("case_name"),
                }
                for reco in dashboard.get("reco") or []
            ],
        }
        if dashboard.get("warning"):
            result["warning"] = dashboard["warning"]
        results.append(result)
    return {"results": results}


def format_document_response(response: dict[str, Any]) -> dict[str, Any]:
    """
    Document answer with its cited pages (retrieved chunks and uncited sources are left out).
    {"answer": "... [1].", "citations": {"1": {"source": "manual.pdf", "page": 3, "file_location": "/home/asset/manual.pdf"}}}
    -> {"answer": "... [1].", "references": [{"ref": "1", "document": "manual.pdf", "page": 3, "link": "https://<host>/api/sources?file_path=%2Fhome%2Fasset%2Fmanual.pdf#page=3"}]}
    "link" is only added when DOCUMENT_BASE_URL is set in .env; "[1]" in the answer then becomes the clickable "[[1]](link)".
    """
    references = []
    answer = response.get("answer") or ""
    for ref, citation in (response["citations"] or {}).items():
        reference = {"ref": ref, "document": citation.get("source"), "page": citation.get("page")}
        if penai_conn_settings.DOCUMENT_BASE_URL and citation.get("file_location"):
            # #page=N opens the PDF at the cited page
            page_anchor = f"#page={citation['page']}" if citation.get("page") else ""
            # safe="" also encodes "/", as in the links of the PenAI UI
            file_path = quote(citation["file_location"], safe="")
            reference["link"] = f"{penai_conn_settings.DOCUMENT_BASE_URL}{app_settings.PENAI.DOCUMENT_ENDPOINT}?file_path={file_path}{page_anchor}"
            answer = answer.replace(f"[{ref}]", f"[[{ref}]]({reference['link']})")
        references.append(reference)
    return {"answer": answer, "references": references}


def format_analyze_response(response: dict[str, Any]) -> dict[str, Any]:
    """
    Plot of the analyze agent: graph_data (complete Plotly figures) is sent unchanged, param_history etc. are left out.
    {"graph_data": [{"data": [...], "layout": {...}}], "summary": "", "observation": "...", "param_history": {...}}
    -> {"graph_data": [{"data": [...], "layout": {...}}], "observation": "..."}
    "summary" and "observation" are only added when they are not empty.
    """
    texts = {key: response[key] for key in ("summary", "observation") if response.get(key)}
    return {"graph_data": response["graph_data"], **texts}


# Key in the PenAI response -> its format function. Add one line here for each new module.
RESPONSE_FORMATTERS: dict[str, Callable[[dict[str, Any]], dict[str, Any]]] = {
    "optimax_data": format_optimax_response,
    "health_data": format_health_response,
    "kpi_data": format_health_response,
    "alerts": format_alert_response,
    "controllers": format_apc_response,
    "tag_data": format_tag_response,
    "dashboard_data": format_dashboard_response,
    "citations": format_document_response,
    "graph_data": format_analyze_response,
}


def format_query_result(result: QueryResult, session_id: str, clarification_ids: list[str]) -> dict[str, Any]:
    """
    Build the ask_penai / answer_clarification tool result.
    clarification_ids: ids given to result.clarification, in the same order (empty when none).
    """
    # CASE 1: PenAI execution failed
    if result.api_status != constants.API_STATUS_COMPLETED:
        return {
            "session_id": session_id,
            "status": constants.API_STATUS_FAILED,
            "error": result.error or "PenAI failed without an error message.",
            "next_step": prompt.NEXT_STEP_FAILED,
        }

    # CASE 2: PenAI needs clarification
    if result.clarification:
        return {
            "session_id": session_id,
            "status": "needs_clarification",
            "needs_clarification": [
                {
                    "clarification_id": clarification_id,
                    "question": clarification.question or f"Which {clarification.field or 'option'} do you mean?",
                    "options": [str(option.label) for option in clarification.options],
                }
                for clarification_id, clarification in zip(clarification_ids, result.clarification, strict=True)
            ],
            "next_step": prompt.NEXT_STEP_CLARIFY,
        }

    # CASE 3: PenAI completed successfully
    # One entry per agent answer
    answers = []
    # How to show these answers: the table rule for all agents, then the rules of the agents that answered (each once)
    format_instructions = [prompt.SCROLL_TABLE_INSTRUCTION]
    for task in result.result:
        response = task.response
        data_key = next((key for key in RESPONSE_FORMATTERS if key in response), None) if isinstance(response, dict) else None
        if data_key:
            try:
                formatted = RESPONSE_FORMATTERS[data_key](response)
                # e.g. "All external targets are achieved for ..."
                if response.get("message"):
                    formatted["message"] = response["message"]
                response = formatted
                instruction = prompt.FORMAT_INSTRUCTIONS.get(data_key)
                if instruction and instruction not in format_instructions:
                    format_instructions.append(instruction)
            except Exception:
                # PenAI changed its format: send the unfiltered response rather than lose the answer
                logger.exception("Could not format the %s response", data_key)
        answer = {"agent": task.agent, "status": task.status, "type": task.type, "response": response}
        if task.error:
            answer["error"] = task.error
        answers.append(answer)

    output: dict[str, Any] = {
        "session_id": session_id,
        "status": constants.API_STATUS_COMPLETED,
        "answers": answers,
    }
    if result.follow_up:
        output["suggested_follow_ups"] = result.follow_up
        format_instructions.append(prompt.FOLLOW_UP_INSTRUCTION)
    output["format_instructions"] = format_instructions
    # No data: tell Claude not to retry on its own
    if any(task.status == "data_not_found" for task in result.result):
        output["next_step"] = prompt.NEXT_STEP_NO_DATA
    # One agent failed while the request itself completed
    elif any(task.status == "failed" for task in result.result):
        output["next_step"] = prompt.NEXT_STEP_FAILED
    return output
