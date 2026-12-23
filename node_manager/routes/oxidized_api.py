"""
Oxidized API routes - Oxidized integration endpoints.
"""

import difflib
from datetime import datetime, timezone
from flask import request, jsonify
from routes import oxidized_api_bp
from routes.auth import admin_required
from services.oxidized_service import (
    get_oxidized_node_status,
    get_oxidized_nodes_status,
    get_oxidized_config,
    get_oxidized_version_history,
    get_oxidized_version_config,
    trigger_oxidized_backup,
    _backup_last_status,
    _parse_backup_time,
    is_oxidized_connection_failure_status,
    is_valid_oxidized_config,
    read_oxidized_interval,
    write_oxidized_interval,
    get_oxidized_info,
)
from services.docker_service import restart_oxidized_container
from models.node import Node
from services import activity_log_service, notification_service
import threading
import time
import os

# Configuration (will be set by app.py)
OXIDIZED_API_URL = os.getenv("OXIDIZED_API_URL", "http://oxidized:8888")
OXIDIZED_CONFIG_FILE = "/oxidized_config/config"


def set_config(oxidized_url, oxidized_config_file):
    """Set configuration from app.py."""
    global OXIDIZED_API_URL, OXIDIZED_CONFIG_FILE
    OXIDIZED_API_URL = oxidized_url
    OXIDIZED_CONFIG_FILE = oxidized_config_file


def _status_entries(status_data):
    """Yield (name, payload) pairs for either supported Oxidized status shape."""
    if isinstance(status_data, list):
        for item in status_data:
            if isinstance(item, dict):
                name = item.get("name") or item.get("full_name")
                if name:
                    yield name, item
    elif isinstance(status_data, dict):
        if status_data.get("name") or status_data.get("full_name"):
            yield status_data.get("name") or status_data.get("full_name"), status_data
        else:
            for name, item in status_data.items():
                if isinstance(item, dict):
                    yield name, item


def _normalize_backup_time(value):
    parsed = _parse_backup_time(value)
    return parsed.isoformat(timespec="seconds") if parsed else None


def _normalize_epoch(value):
    """Convert Unix or ISO timestamps to seconds; empty/invalid values are None."""
    parsed = _parse_backup_time(value)
    return int(parsed.timestamp()) if parsed else None


def _compare_configurations(old_config, new_config):
    """Return SequenceMatcher-aligned lines and edit-aware change counts."""
    old_lines = old_config.splitlines()
    new_lines = new_config.splitlines()
    matcher = difflib.SequenceMatcher(
        None, old_lines, new_lines, autojunk=False
    )
    aligned_lines = []
    same = added = removed = changed = 0
    old_line_num = new_line_num = 0

    def append_line(line_type, old_content="", new_content=""):
        nonlocal old_line_num, new_line_num
        has_old = line_type not in {"insert"}
        has_new = line_type not in {"delete"}
        if has_old:
            old_line_num += 1
        if has_new:
            new_line_num += 1
        aligned_lines.append(
            {
                "type": line_type,
                "old_line": old_line_num if has_old else None,
                "new_line": new_line_num if has_new else None,
                "old_content": old_content if has_old else "",
                "new_content": new_content if has_new else "",
            }
        )

    def lines_are_corresponding(old_line, new_line):
        old_normalized = " ".join(old_line.lower().split())
        new_normalized = " ".join(new_line.lower().split())
        if not old_normalized or not new_normalized:
            return False
        old_tokens = set(old_normalized.split())
        new_tokens = set(new_normalized.split())
        if not old_tokens.intersection(new_tokens):
            return False
        similarity = difflib.SequenceMatcher(
            None, old_normalized, new_normalized, autojunk=False
        ).ratio()
        return similarity >= 0.55

    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        old_count = i2 - i1
        new_count = j2 - j1
        if tag == "equal":
            same += old_count
            for offset in range(old_count):
                append_line(
                    "equal",
                    old_lines[i1 + offset],
                    new_lines[j1 + offset],
                )
        elif tag == "replace":
            paired_count = min(old_count, new_count)
            for offset in range(paired_count):
                old_line = old_lines[i1 + offset]
                new_line = new_lines[j1 + offset]
                if lines_are_corresponding(old_line, new_line):
                    changed += 1
                    append_line("modified", old_line, new_line)
                else:
                    removed += 1
                    added += 1
                    append_line("delete", old_line)
                    append_line("insert", new_content=new_line)
            for offset in range(paired_count, old_count):
                removed += 1
                append_line("delete", old_lines[i1 + offset])
            for offset in range(paired_count, new_count):
                added += 1
                append_line("insert", new_content=new_lines[j1 + offset])
        elif tag == "delete":
            removed += old_count
            for offset in range(old_count):
                append_line("delete", old_lines[i1 + offset])
        elif tag == "insert":
            added += new_count
            for offset in range(new_count):
                append_line("insert", new_content=new_lines[j1 + offset])

    stats = {
        "same": same,
        "added": added,
        "removed": removed,
        "changed": changed,
        # Preserve the original names for existing API clients.
        "equal": same,
        "insert": added,
        "delete": removed,
    }
    return aligned_lines, stats


# How far before the run's start a stored version may be and still count as
# produced by that run (Git commit times vs. Oxidized job times can differ).
VERSION_TIME_TOLERANCE_SECONDS = 120
# Used when Oxidized does not report when the run started.
DEFAULT_RUN_WINDOW_SECONDS = 900
# Oxidized marks a run finished before it commits the new version to Git, so
# the version can show up a few seconds late. Re-check for this long before
# concluding the run changed nothing.
PENDING_DIFF_MAX_AGE_SECONDS = 120


def _latest_backup_diff_stats(node_name, completed_at=None, started_at=None):
    """Change counts for the backup that just finished: newest vs. previous version.

    Oxidized stores a new version only when the configuration changed. When
    the newest stored version is older than this run, the run changed nothing,
    so report "no change" instead of repeating the previous run's counts.

    The result carries "_resolved": False while the counts may still change:
    the run's version is not in Git yet, or a version could not be read.
    """
    no_change = {"added": 0, "removed": 0, "changed": 0, "_resolved": True}
    history = get_oxidized_version_history(node_name)
    if len(history) < 2:
        return no_change
    newest, previous = history[0], history[1]
    completed_epoch = _normalize_epoch(completed_at)
    if completed_epoch is not None:
        run_start = _normalize_epoch(started_at)
        if run_start is None:
            run_start = completed_epoch - DEFAULT_RUN_WINDOW_SECONDS
        newest_epoch = _normalize_epoch(newest.get("time"))
        if (
            newest_epoch is not None
            and newest_epoch < run_start - VERSION_TIME_TOLERANCE_SECONDS
        ):
            return dict(no_change, _resolved=False)
    old_config = get_oxidized_version_config(
        node_name, previous.get("oid"), _normalize_epoch(previous.get("time"))
    )
    new_config = get_oxidized_version_config(
        node_name, newest.get("oid"), _normalize_epoch(newest.get("time"))
    )
    if not isinstance(old_config, str) or not isinstance(new_config, str):
        return {"added": None, "removed": None, "changed": None, "_resolved": False}
    _, stats = _compare_configurations(old_config, new_config)
    return {
        "added": stats["added"],
        "removed": stats["removed"],
        "changed": stats["changed"],
        "_resolved": True,
    }


# Successful runs whose change counts were not final when logged. Each poll
# re-checks them and fixes the log row (and sends the delayed notification).
_pending_diff_checks = []


def _log_backup_success(node_name, ip, timestamp, started_at, source):
    """Write the SUCCESS row and notify, or defer both until Git catches up."""
    diff_stats = _latest_backup_diff_stats(
        node_name, completed_at=timestamp, started_at=started_at
    )
    entry = activity_log_service.append_entry(
        node_name,
        ip,
        "SUCCESS",
        insert=diff_stats.get("added"),
        delete=diff_stats.get("removed"),
        changed=diff_stats.get("changed"),
        timestamp=timestamp,
    )
    if diff_stats.get("_resolved", True):
        _notify_success(node_name, ip, timestamp, source, diff_stats)
    else:
        _pending_diff_checks.append(
            {
                "node": node_name,
                "ip": ip,
                "timestamp": entry.get("timestamp", timestamp),
                "completed_at": timestamp,
                "started_at": started_at,
                "source": source,
                "fallback": diff_stats,
                "queued": time.monotonic(),
            }
        )
    return entry


def _notify_success(node_name, ip, timestamp, source, diff_stats):
    notification_service.notify_backup_result(
        node_name,
        ip,
        "SUCCESS",
        added=diff_stats.get("added"),
        removed=diff_stats.get("removed"),
        changed=diff_stats.get("changed"),
        timestamp=timestamp,
        source=source,
    )


def _resolve_pending_diffs():
    """Finish change counts for recent runs whose Git version arrived late."""
    still_pending = []
    for item in _pending_diff_checks:
        stats = _latest_backup_diff_stats(
            item["node"],
            completed_at=item["completed_at"],
            started_at=item["started_at"],
        )
        expired = (
            time.monotonic() - item["queued"] >= PENDING_DIFF_MAX_AGE_SECONDS
        )
        if not stats.get("_resolved", True) and not expired:
            still_pending.append(item)
            continue
        if not stats.get("_resolved", True):
            # No new version appeared: the run really changed nothing.
            stats = (
                {"added": 0, "removed": 0, "changed": 0}
                if stats.get("added") is None
                else stats
            )
        activity_log_service.update_entry_diff(
            item["node"],
            item["timestamp"],
            insert=stats.get("added"),
            delete=stats.get("removed"),
            changed=stats.get("changed"),
        )
        _notify_success(
            item["node"], item["ip"], item["completed_at"], item["source"], stats
        )
    _pending_diff_checks[:] = still_pending


# The dashboard poll and the background watcher both reconcile results; the
# lock keeps them from logging (and notifying) the same run twice.
_reconcile_lock = threading.Lock()


def _record_scheduled_backup_results(status_data):
    """Validate newly completed Oxidized runs and persist their final outcomes."""
    with _reconcile_lock:
        _record_scheduled_backup_results_locked(status_data)


def _record_scheduled_backup_results_locked(status_data):
    _resolve_pending_diffs()
    for node_name, payload in _status_entries(status_data):
        node = Node.get_by_name(node_name)
        if not node:
            continue

        stats = payload.get("stats") or {}
        if not isinstance(stats, dict):
            stats = {}
        last_data = stats.get("last") or payload.get("last") or {}
        completed_at = _normalize_backup_time(last_data)
        status_value = _backup_last_status(payload)

        if completed_at and completed_at != _normalize_backup_time(node.last_backup):
            is_connection_failure = is_oxidized_connection_failure_status(
                status_value
            )
            config_is_valid = (
                is_valid_oxidized_config(get_oxidized_config(node_name))
                if status_value in {"success", "successful"}
                else False
            )
            final_status = (
                "success"
                if config_is_valid and not is_connection_failure
                else "no_connection"
                if is_connection_failure
                else "failed"
            )
            node.last_backup = completed_at
            node.last_status = final_status
            node.save()

            if final_status == "success":
                _log_backup_success(
                    node_name,
                    node.ip,
                    completed_at,
                    last_data.get("start") if isinstance(last_data, dict) else None,
                    "scheduled",
                )
            else:
                activity_log_service.append_entry(
                    node_name, node.ip, "FAILED", timestamp=completed_at
                )
                notification_service.notify_backup_result(
                    node_name,
                    node.ip,
                    "FAILED",
                    timestamp=completed_at,
                    source="scheduled",
                )
            payload["status"] = node.last_status
            continue

        error_text = " ".join(
            str(source.get(key) or "")
            for source in (payload, stats, last_data if isinstance(last_data, dict) else {})
            for key in ("error", "exception", "message")
        ).lower()
        has_error_message = any(
            marker in error_text
            for marker in (
                "node not found",
                "connection refused",
                "timed out",
                "timeout",
                "authentication failed",
                "auth failed",
                "failed to connect",
            )
        )
        has_failed_status = status_value in {
            "failed",
            "error",
            "failure",
            "no_connection",
        } or is_oxidized_connection_failure_status(status_value)
        if has_failed_status or has_error_message:
            final_status = (
                "no_connection"
                if is_oxidized_connection_failure_status(status_value)
                or any(
                    marker in error_text
                    for marker in (
                        "connection refused",
                        "timed out",
                        "timeout",
                        "authentication failed",
                        "auth failed",
                        "failed to connect",
                        "unreachable",
                    )
                )
                else "failed"
            )
            should_log_failure = node.last_status != final_status
            node.last_status = final_status
            node.save()
            if should_log_failure:
                activity_log_service.append_entry(node_name, node.ip, "FAILED")
                notification_service.notify_backup_result(
                    node_name, node.ip, "FAILED", source="scheduled"
                )
        elif not node.last_backup and status_value in {"", "pending"}:
            node.last_status = "no_connection"
            node.save()

        if node.last_status in {"success", "failed", "no_connection"}:
            payload["status"] = node.last_status


def poll_oxidized_status_once():
    """Reconcile Oxidized results without a browser (background watcher)."""
    status = get_oxidized_nodes_status()
    if status:
        _record_scheduled_backup_results(status)


def start_background_status_watcher(interval_seconds=60):
    """Record scheduled backups and send alerts even when nobody is logged in."""

    def loop():
        import time

        while True:
            try:
                poll_oxidized_status_once()
            except Exception as exc:
                print(f"Background status watcher error: {exc}")
            time.sleep(interval_seconds)

    thread = threading.Thread(target=loop, name="oxidized-status-watcher", daemon=True)
    thread.start()
    return thread


@oxidized_api_bp.route("/api/oxidized/status", methods=["GET"])
def oxidized_status():
    """Get all nodes Oxidized status."""
    status = get_oxidized_nodes_status()
    if not status:
        # Oxidized was slow/unreachable (the service returns [] on error), or
        # it has not loaded its node list yet. Don't flip every device to
        # "Not Connected": serve the last known result from the database.
        return jsonify(_last_known_status_from_database())
    _record_scheduled_backup_results(status)
    return jsonify(status)


def _last_known_status_from_database():
    fallback = []
    for node in Node.get_all():
        status_value = node.last_status or ""
        if status_value not in {"success", "failed", "no_connection"}:
            continue
        fallback.append(
            {
                "name": node.name,
                "ip": node.ip,
                "status": status_value,
                "last": {"end": node.last_backup, "status": status_value}
                if node.last_backup
                else None,
                "stale": True,
            }
        )
    return fallback


@oxidized_api_bp.route("/api/oxidized/info", methods=["GET"])
def oxidized_info():
    """Get Oxidized global config info."""
    info = get_oxidized_info()
    return jsonify(info)


@oxidized_api_bp.route("/api/oxidized/interval", methods=["GET"])
def oxidized_get_interval():
    """Get current backup interval in minutes."""
    seconds = read_oxidized_interval()
    return jsonify({"interval_seconds": seconds, "interval_minutes": seconds // 60})


@oxidized_api_bp.route("/api/oxidized/interval", methods=["PUT", "POST"])
@admin_required
def oxidized_set_interval():
    """Set backup interval."""
    data = request.get_json(silent=True) or {}
    minutes = data.get("minutes")

    if not minutes:
        return jsonify({"success": False, "error": "minutes is required"}), 400

    try:
        minutes = int(minutes)
        if minutes < 1 or minutes > 10080:
            return jsonify(
                {"success": False, "error": "minutes must be between 1 and 10080"}
            ), 400
    except ValueError:
        return jsonify(
            {"success": False, "error": "minutes must be a valid integer"}
        ), 400

    seconds = minutes * 60
    if write_oxidized_interval(seconds):
        # Config changes require container restart
        restart_oxidized_container()
        return jsonify(
            {"success": True, "interval_seconds": seconds, "interval_minutes": minutes}
        )

    return jsonify({"success": False, "error": "Failed to write config"}), 500


@oxidized_api_bp.route("/api/oxidized/node/<node_name>/status", methods=["GET"])
def oxidized_node_status(node_name):
    """Get single node Oxidized status."""
    status = get_oxidized_node_status(node_name)
    if status:
        return jsonify(status)
    return jsonify({"error": "Node not found in Oxidized"}), 404


@oxidized_api_bp.route("/api/oxidized/node/<node_name>/config", methods=["GET"])
def oxidized_node_config(node_name):
    """Get node current config."""
    config = get_oxidized_config(node_name)
    if is_valid_oxidized_config(config):
        return jsonify({"config": config})
    return jsonify({"error": "Failed to get a valid configuration"}), 502


@oxidized_api_bp.route("/api/oxidized/node/<node_name>/history", methods=["GET"])
@oxidized_api_bp.route("/api/oxidized/node/<node_name>/versions", methods=["GET"])
def oxidized_node_history(node_name):
    """Get node version history (history and versions route aliases)."""
    history = get_oxidized_version_history(node_name)
    return jsonify(history)


@oxidized_api_bp.route(
    "/api/oxidized/node/<node_name>/history/<int:version_num>", methods=["GET"]
)
def oxidized_node_version_config(node_name, version_num):
    """Get node specific version config by integer version number."""
    config = get_oxidized_version_config(node_name, version_num)
    if is_valid_oxidized_config(config):
        return jsonify({"config": config})
    return jsonify({"error": "Failed to get version config"}), 404


@oxidized_api_bp.route(
    "/api/oxidized/node/<node_name>/version", methods=["GET"]
)
def oxidized_node_version_by_oid(node_name):
    """Get node specific version config by oid (git commit hash).

    Query params:
        oid: git commit oid (required)
        epoch: Unix timestamp in seconds (optional). If the oid doesn't exist in
              git (Oxidized cache bug), this timestamp is used to find the
              correct commit. Accepts both numeric strings and ISO date strings.
    """
    oid = request.args.get("oid")
    epoch = _normalize_epoch(request.args.get("epoch"))
    if not oid:
        return jsonify({"error": "Missing required parameter: oid"}), 400

    config = get_oxidized_version_config(node_name, oid, epoch)
    if is_valid_oxidized_config(config):
        return jsonify({"config": config})
    return jsonify({"error": "Failed to get version config"}), 404


@oxidized_api_bp.route("/api/oxidized/node/<node_name>/backup", methods=["POST"])
def oxidized_node_backup(node_name):
    """Trigger immediate backup."""
    node = Node.get_by_name(node_name)
    if not node:
        return jsonify({"success": False, "error": "Backup failed"}), 404

    triggered_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    result = trigger_oxidized_backup(node_name)
    if not result.get("success"):
        result_status = result.get("status")
        failure_type = result.get("failure_type")
        if result.get("pending") or failure_type == "polling_timeout":
            node.last_status = "pending"
            node.save()
            return jsonify(
                {
                    "success": False,
                    "pending": True,
                    "status": node.last_status,
                    "last_backup": node.last_backup,
                    "failure_type": "polling_timeout",
                    "activity_entry": None,
                    "error": result.get("error") or "Backup is still pending in Oxidized",
                }
            ), 202

        is_actual_backup_failure = (
            result_status == "no_connection"
            or failure_type
            in {
                "connection_failure",
                "backup_failure",
                "invalid_status",
                "invalid_configuration",
            }
            or failure_type is None
        )
        if not is_actual_backup_failure:
            http_status = 504 if failure_type in {
                "oxidized_request_timeout",
                "oxidized_unavailable",
            } else 502
            return jsonify(
                {
                    "success": False,
                    "status": node.last_status,
                    "last_backup": node.last_backup,
                    "failure_type": failure_type,
                    "activity_entry": None,
                    "error": result.get("error") or "Oxidized request failed",
                }
            ), http_status

        node.last_status = (
            "no_connection"
            if result_status == "no_connection"
            or failure_type == "connection_failure"
            else "failed"
        )
        completed_at = _normalize_backup_time(result.get("last_backup"))
        if completed_at and failure_type != "polling_timeout":
            node.last_backup = completed_at
        failed_at = (
            completed_at
            if completed_at and failure_type != "polling_timeout"
            else datetime.now(timezone.utc).isoformat(timespec="seconds")
        )
        node.save()
        activity_entry = activity_log_service.append_entry(
            node_name, node.ip, "FAILED", timestamp=failed_at
        )
        notification_service.notify_backup_result(
            node_name, node.ip, "FAILED", timestamp=failed_at, source="manual"
        )
        if (
            result_status == "no_connection"
            or failure_type
            in {
                "connection_failure",
            }
        ):
            http_status = 502
        else:
            http_status = 500
        return jsonify(
            {
                "success": False,
                "status": node.last_status,
                "last_backup": node.last_backup,
                "failure_type": failure_type,
                "activity_entry": activity_entry,
                "error": result.get("error") or "Backup failed",
            }
        ), http_status

    node.last_status = "success"
    node.last_backup = _normalize_backup_time(result.get("last_backup")) or (
        datetime.now(timezone.utc).isoformat(timespec="seconds")
    )
    node.save()
    # Same lock as the status poll: both may queue or resolve pending diffs.
    with _reconcile_lock:
        activity_entry = _log_backup_success(
            node_name, node.ip, node.last_backup, triggered_at, "manual"
        )
    return jsonify(
        {
            "success": True,
            "status": node.last_status,
            "last_backup": node.last_backup,
            "activity_entry": activity_entry,
        }
    )


@oxidized_api_bp.route(
    "/api/oxidized/node/<node_name>/diff", methods=["GET"]
)
def oxidized_node_diff(node_name):
    """Get diff between two versions - returns aligned line data for split-pane view."""
    oid1 = request.args.get("oid1")
    oid2 = request.args.get("oid2")
    epoch1 = _normalize_epoch(request.args.get("epoch1"))
    epoch2 = _normalize_epoch(request.args.get("epoch2"))

    if not oid1 or not oid2:
        return jsonify({"error": "Missing oid parameters"}), 400

    config1 = get_oxidized_version_config(node_name, oid1, epoch1)
    config2 = get_oxidized_version_config(node_name, oid2, epoch2)
    if config1 is None or config2 is None:
        return jsonify({"error": "Failed to get version configs"}), 404

    aligned_lines, stats = _compare_configurations(config1, config2)
    return jsonify({
        "aligned_lines": aligned_lines,
        "stats": stats,
    })


@oxidized_api_bp.route("/api/oxidized/restart", methods=["POST"])
@admin_required
def oxidized_restart():
    """Restart Oxidized container to reload config."""
    from services.docker_service import restart_oxidized_container

    success = restart_oxidized_container()
    if success:
        return jsonify({"success": True, "message": "Oxidized container restarted"})
    return jsonify({"success": False, "error": "Restart failed, please check container status"}), 500


@oxidized_api_bp.route("/api/oxidized/token", methods=["GET"])
def oxidized_get_token():
    """Get Oxidized API token (masked for security)."""
    from database import get_config_setting
    token = get_config_setting("oxidized_api_token", "")
    # Return masked token for security
    masked = token[:8] + "..." + token[-4:] if len(token) > 12 else "****" if token else ""
    return jsonify({
        "has_token": bool(token),
        "token_masked": masked
    })


@oxidized_api_bp.route("/api/oxidized/token", methods=["PUT", "POST"])
@admin_required
def oxidized_set_token():
    """Set Oxidized API token."""
    from database import set_config_setting
    import services.oxidized_service as oxidized_service

    data = request.json
    token = data.get("token", "").strip() if data else ""

    # Save to database
    set_config_setting("oxidized_api_token", token, "oxidized")

    # Update oxidized_service with new token
    oxidized_service.set_config(OXIDIZED_API_URL, OXIDIZED_CONFIG_FILE, token)

    return jsonify({
        "success": True,
        "has_token": bool(token),
        "token_masked": token[:8] + "..." + token[-4:] if len(token) > 12 else "****" if token else ""
    })
