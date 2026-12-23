"""Tests for validating manual and Oxidized-scheduled backup results."""

from models.node import Node
from services import activity_log_service, oxidized_service


def _create_node(name="edge-router"):
    return Node(
        name=name,
        ip="192.0.2.10",
        model="ios",
        username="test",
        password="test",
    ).save()


def test_oxidized_config_validator_rejects_empty_and_error_responses():
    assert not oxidized_service.is_valid_oxidized_config("")
    assert not oxidized_service.is_valid_oxidized_config("Node not found")
    assert not oxidized_service.is_valid_oxidized_config("Connection refused")
    assert oxidized_service.is_valid_oxidized_config("hostname edge-router\n")


def test_http_200_without_valid_config_is_not_a_success(monkeypatch):
    class OxidizedResponse:
        status_code = 200

        @staticmethod
        def json():
            return {"name": "edge-router"}

    monkeypatch.setattr(
        oxidized_service.requests,
        "get",
        lambda *_args, **_kwargs: OxidizedResponse(),
    )
    monkeypatch.setattr(
        oxidized_service,
        "get_oxidized_config",
        lambda _name: "Connection refused",
    )
    monkeypatch.setattr(oxidized_service, "get_oxidized_version_history", lambda _name: [])
    monkeypatch.setattr(
        oxidized_service, "get_oxidized_node_status", lambda _name, **_kwargs: None
    )
    monkeypatch.setattr(oxidized_service, "BACKUP_COMPLETION_POLL_ATTEMPTS", 1)

    result = oxidized_service.trigger_oxidized_backup("edge-router")

    assert result["success"] is False


def test_manual_backup_waits_for_new_oxidized_completion_time(monkeypatch):
    class OxidizedResponse:
        status_code = 200

        @staticmethod
        def json():
            return {"name": "edge-router"}

    statuses = iter(
        [
            {"stats": {"last": {"end": "2026-01-01T00:00:00Z", "status": "success"}}},
            {"stats": {"last": {"end": "2026-01-01T00:00:00Z", "status": "success"}}},
            {"stats": {"last": {"end": "2026-01-01T00:00:01Z", "status": "success"}}},
        ]
    )
    monkeypatch.setattr(
        oxidized_service.requests,
        "get",
        lambda *_args, **_kwargs: OxidizedResponse(),
    )
    monkeypatch.setattr(
        oxidized_service,
        "get_oxidized_node_status",
        lambda _name, **_kwargs: next(statuses),
    )
    monkeypatch.setattr(
        oxidized_service, "get_oxidized_config", lambda _name: "hostname edge-router\n"
    )
    monkeypatch.setattr(oxidized_service.time, "sleep", lambda *_args: None)
    monkeypatch.setattr(oxidized_service, "BACKUP_COMPLETION_POLL_ATTEMPTS", 3)
    monkeypatch.setattr(oxidized_service, "BACKUP_COMPLETION_POLL_INTERVAL_SECONDS", 1)

    result = oxidized_service.trigger_oxidized_backup("edge-router")

    assert result == {
        "success": True,
        "status": "success",
        "last_backup": "2026-01-01T00:00:01+00:00",
    }


def test_manual_backup_accepts_updated_completion_time(monkeypatch):
    class OxidizedResponse:
        status_code = 200

        @staticmethod
        def json():
            return {"name": "edge-router"}

    statuses = iter(
        [
            {"stats": {"last": {"end": "2026-01-01T00:00:00Z", "status": "success"}}},
            {"stats": {"last": {"end": "2026-01-01T00:00:01Z", "status": "success"}}},
        ]
    )
    monkeypatch.setattr(
        oxidized_service.requests,
        "get",
        lambda *_args, **_kwargs: OxidizedResponse(),
    )
    monkeypatch.setattr(
        oxidized_service,
        "get_oxidized_node_status",
        lambda _name, **_kwargs: next(statuses),
    )
    monkeypatch.setattr(
        oxidized_service, "get_oxidized_config", lambda _name: "hostname edge-router\n"
    )
    monkeypatch.setattr(oxidized_service.time, "sleep", lambda *_args: None)
    monkeypatch.setattr(oxidized_service, "BACKUP_COMPLETION_POLL_ATTEMPTS", 1)
    monkeypatch.setattr(oxidized_service, "BACKUP_COMPLETION_POLL_INTERVAL_SECONDS", 1)

    result = oxidized_service.trigger_oxidized_backup("edge-router")

    assert result == {
        "success": True,
        "status": "success",
        "last_backup": "2026-01-01T00:00:01+00:00",
    }


def test_manual_backup_reports_new_oxidized_failure_status(monkeypatch):
    class OxidizedResponse:
        status_code = 200

        @staticmethod
        def json():
            return {}

    statuses = iter(
        [
            {"stats": {"last": {"end": "2026-01-01T00:00:00Z", "status": "success"}}},
            {"stats": {"last": {"end": "2026-01-01T00:00:01Z", "status": "no_connection"}}},
        ]
    )
    monkeypatch.setattr(
        oxidized_service.requests,
        "get",
        lambda *_args, **_kwargs: OxidizedResponse(),
    )
    monkeypatch.setattr(
        oxidized_service,
        "get_oxidized_node_status",
        lambda _name, **_kwargs: next(statuses),
    )
    monkeypatch.setattr(oxidized_service, "BACKUP_COMPLETION_POLL_ATTEMPTS", 2)
    monkeypatch.setattr(oxidized_service, "BACKUP_COMPLETION_POLL_INTERVAL_SECONDS", 1)

    result = oxidized_service.trigger_oxidized_backup("edge-router")

    assert result["success"] is False
    assert result["status"] == "failed"
    assert result["last_backup"] == "2026-01-01T00:00:01+00:00"
    assert "no_connection" in result["error"]


def test_manual_backup_reports_no_connection_transition_without_timestamp(monkeypatch):
    class OxidizedResponse:
        status_code = 200

        @staticmethod
        def json():
            return {}

    statuses = iter(
        [
            {"stats": {"last": {"end": "2026-01-01T00:00:00Z", "status": "success"}}},
            {"stats": {"last": {"status": "no_connection"}}},
        ]
    )
    monkeypatch.setattr(
        oxidized_service.requests,
        "get",
        lambda *_args, **_kwargs: OxidizedResponse(),
    )
    monkeypatch.setattr(
        oxidized_service,
        "get_oxidized_node_status",
        lambda _name, **_kwargs: next(statuses),
    )
    monkeypatch.setattr(oxidized_service, "BACKUP_COMPLETION_POLL_ATTEMPTS", 2)

    result = oxidized_service.trigger_oxidized_backup("edge-router")

    assert result["success"] is False
    assert result["failure_type"] == "connection_failure"
    assert "no_connection" in result["error"]


def test_manual_backup_detects_no_connection_status_transition(monkeypatch):
    class OxidizedResponse:
        status_code = 200

        @staticmethod
        def json():
            return {}

    statuses = iter(
        [
            {"stats": {"last": {"end": "2026-01-01T00:00:00Z", "status": "success"}}},
            {"stats": {"last": {"end": "2026-01-01T00:00:00Z", "status": "no_connection"}}},
        ]
    )
    monkeypatch.setattr(
        oxidized_service.requests,
        "get",
        lambda *_args, **_kwargs: OxidizedResponse(),
    )
    monkeypatch.setattr(
        oxidized_service,
        "get_oxidized_node_status",
        lambda _name, **_kwargs: next(statuses),
    )
    monkeypatch.setattr(oxidized_service.time, "sleep", lambda *_args: None)
    monkeypatch.setattr(oxidized_service, "BACKUP_COMPLETION_POLL_ATTEMPTS", 2)

    result = oxidized_service.trigger_oxidized_backup("edge-router")

    assert result["success"] is False
    assert result["status"] == "failed"
    assert result["failure_type"] == "connection_failure"
    assert "last_backup" not in result
    assert "no_connection" in result["error"]


def test_manual_backup_timeout_keeps_last_completion_and_reports_pending(monkeypatch):
    class OxidizedResponse:
        status_code = 200

        @staticmethod
        def json():
            return {}

    statuses = iter(
        [
            {"stats": {"last": {"end": "2026-01-01T00:00:00Z", "status": "success"}}},
            {"status": "running", "stats": {"last": {"end": "2026-01-01T00:00:00Z", "status": "success"}}},
            {"status": "running", "stats": {"last": {"end": "2026-01-01T00:00:00Z", "status": "success"}}},
            {"status": "running", "stats": {"last": {"end": "2026-01-01T00:00:00Z", "status": "success"}}},
        ]
    )
    monkeypatch.setattr(
        oxidized_service.requests,
        "get",
        lambda *_args, **_kwargs: OxidizedResponse(),
    )
    monkeypatch.setattr(
        oxidized_service,
        "get_oxidized_node_status",
        lambda _name, **_kwargs: next(statuses),
    )
    monkeypatch.setattr(oxidized_service.time, "sleep", lambda *_args: None)
    monkeypatch.setattr(oxidized_service, "BACKUP_COMPLETION_POLL_ATTEMPTS", 2)

    result = oxidized_service.trigger_oxidized_backup("edge-router")

    assert result["success"] is False
    assert result["status"] == "pending"
    assert result["failure_type"] == "polling_timeout"
    assert result["pending"] is True
    assert result["last_backup"] == "2026-01-01T00:00:00+00:00"


def test_manual_backup_final_status_success_wins_without_config_fetch(monkeypatch):
    class OxidizedResponse:
        status_code = 200

        @staticmethod
        def json():
            return {}

    statuses = iter(
        [
            {
                "stats": {
                    "last": {
                        "end": "2026-01-01T00:00:00Z",
                        "status": "success",
                    }
                }
            },
            {
                "status": "running",
                "stats": {
                    "last": {
                        "end": "2026-01-01T00:00:00Z",
                        "status": "success",
                    }
                },
            },
            {
                "status": "success",
                "stats": {
                    "last": {
                        "end": "2026-01-01T00:00:01Z",
                        "status": "success",
                    }
                },
            },
        ]
    )
    monkeypatch.setattr(
        oxidized_service.requests,
        "get",
        lambda *_args, **_kwargs: OxidizedResponse(),
    )
    monkeypatch.setattr(
        oxidized_service,
        "get_oxidized_node_status",
        lambda _name, **_kwargs: next(statuses),
    )
    monkeypatch.setattr(
        oxidized_service,
        "get_oxidized_config",
        lambda _name: "Connection refused",
    )
    monkeypatch.setattr(oxidized_service.time, "sleep", lambda *_args: None)
    monkeypatch.setattr(oxidized_service, "BACKUP_COMPLETION_POLL_ATTEMPTS", 1)

    result = oxidized_service.trigger_oxidized_backup("edge-router")

    assert result == {
        "success": True,
        "status": "success",
        "last_backup": "2026-01-01T00:00:01+00:00",
    }


def test_manual_backup_reconciles_success_after_non_200_trigger_response(monkeypatch):
    class OxidizedResponse:
        status_code = 500

        @staticmethod
        def json():
            return {}

    statuses = iter(
        [
            {"stats": {"last": {"end": "2026-01-01T00:00:00Z", "status": "success"}}},
            {"stats": {"last": {"end": "2026-01-01T00:00:01Z", "status": "success"}}},
        ]
    )
    monkeypatch.setattr(
        oxidized_service.requests,
        "get",
        lambda *_args, **_kwargs: OxidizedResponse(),
    )
    monkeypatch.setattr(
        oxidized_service,
        "get_oxidized_node_status",
        lambda _name, **_kwargs: next(statuses),
    )

    result = oxidized_service.trigger_oxidized_backup("edge-router")

    assert result == {
        "success": True,
        "status": "success",
        "last_backup": "2026-01-01T00:00:01+00:00",
    }


def test_manual_backup_timeout_does_not_accept_stale_success(monkeypatch):
    class OxidizedResponse:
        status_code = 200

        @staticmethod
        def json():
            return {}

    previous_success = {
        "stats": {
            "last": {
                "end": "2026-01-01T00:00:00Z",
                "status": "success",
            }
        }
    }
    statuses = iter([previous_success, previous_success, previous_success])
    monkeypatch.setattr(
        oxidized_service.requests,
        "get",
        lambda *_args, **_kwargs: OxidizedResponse(),
    )
    monkeypatch.setattr(
        oxidized_service,
        "get_oxidized_node_status",
        lambda _name, **_kwargs: next(statuses),
    )
    monkeypatch.setattr(oxidized_service.time, "sleep", lambda *_args: None)
    monkeypatch.setattr(oxidized_service, "BACKUP_COMPLETION_POLL_ATTEMPTS", 1)

    result = oxidized_service.trigger_oxidized_backup("edge-router")

    assert result["success"] is False
    assert result["status"] == "pending"
    assert result["failure_type"] == "polling_timeout"


def test_backup_time_normalization_accepts_utc_and_epoch():
    from routes.oxidized_api import _normalize_backup_time, _normalize_epoch

    assert _normalize_backup_time("2026-01-01 00:00:00 UTC") == (
        "2026-01-01T00:00:00+00:00"
    )
    assert _normalize_backup_time(1767225600) == "2026-01-01T00:00:00+00:00"
    assert _normalize_epoch("2026-01-01T00:00:00Z") == 1767225600


def test_manual_backup_failure_is_persisted(test_client_with_auth, monkeypatch, tmp_path):
    node = _create_node()
    monkeypatch.setattr(
        activity_log_service, "ACTIVITY_LOG_FILE", str(tmp_path / "activity.log")
    )
    monkeypatch.setattr(
        "routes.oxidized_api.trigger_oxidized_backup",
        lambda _name: {"success": False, "error": "connection refused"},
    )

    response = test_client_with_auth.post(
        f"/api/oxidized/node/{node.name}/backup"
    )

    assert response.status_code == 500
    assert response.json["success"] is False
    assert response.json["status"] == "failed"
    assert Node.get_by_name(node.name).last_status == "failed"
    assert response.json["activity_entry"]["status"] == "FAILED"


def test_manual_poll_timeout_preserves_backup_time_without_failed_activity(
    test_client_with_auth, monkeypatch, tmp_path
):
    node = _create_node()
    node.last_backup = "2026-11-19T10:00:00+00:00"
    node.last_status = "success"
    node.save()
    monkeypatch.setattr(
        activity_log_service, "ACTIVITY_LOG_FILE", str(tmp_path / "activity.log")
    )
    monkeypatch.setattr(
        "routes.oxidized_api.trigger_oxidized_backup",
        lambda _name: {
            "success": False,
            "status": "failed",
            "failure_type": "polling_timeout",
            "last_backup": "2026-11-19T10:00:00+00:00",
            "error": "poll timed out",
        },
    )

    response = test_client_with_auth.post(
        f"/api/oxidized/node/{node.name}/backup"
    )

    saved_node = Node.get_by_name(node.name)
    entries = activity_log_service.read_entries(limit=10)
    assert response.status_code == 202
    assert response.json["success"] is False
    assert response.json["pending"] is True
    assert response.json["failure_type"] == "polling_timeout"
    assert response.json["status"] == "pending"
    assert saved_node.last_backup == "2026-11-19T10:00:00+00:00"
    assert saved_node.last_status == "pending"
    assert response.json["activity_entry"] is None
    assert entries == []


def test_manual_connection_failure_is_distinct_in_database_and_response(
    test_client_with_auth, monkeypatch, tmp_path
):
    node = _create_node()
    monkeypatch.setattr(
        activity_log_service, "ACTIVITY_LOG_FILE", str(tmp_path / "activity.log")
    )
    monkeypatch.setattr(
        "routes.oxidized_api.trigger_oxidized_backup",
        lambda _name: {
            "success": False,
            "status": "failed",
            "failure_type": "connection_failure",
            "error": "authentication failed",
        },
    )

    response = test_client_with_auth.post(
        f"/api/oxidized/node/{node.name}/backup"
    )

    assert response.status_code == 502
    assert response.json["status"] == "no_connection"
    assert response.json["failure_type"] == "connection_failure"
    assert Node.get_by_name(node.name).last_status == "no_connection"
    assert response.json["activity_entry"]["status"] == "FAILED"


def test_manual_backup_success_requires_valid_configuration(
    test_client_with_auth, monkeypatch, tmp_path
):
    node = _create_node()
    monkeypatch.setattr(
        activity_log_service, "ACTIVITY_LOG_FILE", str(tmp_path / "activity.log")
    )
    monkeypatch.setattr(
        "routes.oxidized_api._latest_backup_diff_stats",
        lambda _name, **_kw: {"added": 1, "removed": 0, "changed": 0},
    )
    monkeypatch.setattr(
        "routes.oxidized_api.trigger_oxidized_backup",
        lambda _name: {
            "success": True,
            "status": "success",
            "last_backup": "2026-11-19T10:00:00+00:00",
        },
    )

    response = test_client_with_auth.post(
        f"/api/oxidized/node/{node.name}/backup"
    )

    assert response.status_code == 200
    assert response.json["success"] is True
    assert response.json["status"] == "success"
    assert response.json["activity_entry"]["added"] == 1
    saved_node = Node.get_by_name(node.name)
    assert saved_node.last_status == "success"
    assert saved_node.last_backup == "2026-11-19T10:00:00+00:00"


def test_manual_backup_with_no_git_diff_is_success(
    test_client_with_auth, monkeypatch, tmp_path
):
    node = _create_node()
    monkeypatch.setattr(
        activity_log_service, "ACTIVITY_LOG_FILE", str(tmp_path / "activity.log")
    )
    monkeypatch.setattr(
        "routes.oxidized_api._latest_backup_diff_stats",
        lambda _name, **_kw: {"added": 0, "removed": 0, "changed": 0},
    )
    monkeypatch.setattr(
        "routes.oxidized_api.trigger_oxidized_backup",
        lambda _name: {
            "success": True,
            "status": "success",
            "last_backup": "2026-11-19T10:00:00+00:00",
        },
    )

    response = test_client_with_auth.post(
        f"/api/oxidized/node/{node.name}/backup"
    )

    assert response.status_code == 200
    assert response.json["success"] is True
    assert response.json["status"] == "success"
    assert response.json["activity_entry"]["added"] == 0
    assert response.json["activity_entry"]["removed"] == 0
    assert response.json["activity_entry"]["changed"] == 0


def test_scheduled_backup_result_is_validated_and_logged(
    test_client_with_auth, monkeypatch, tmp_path
):
    node = _create_node()
    activity_log = tmp_path / "activity.log"
    monkeypatch.setattr(
        activity_log_service, "ACTIVITY_LOG_FILE", str(activity_log)
    )
    monkeypatch.setattr(
        "routes.oxidized_api.get_oxidized_nodes_status",
        lambda: [
            {
                "name": node.name,
                "stats": {
                    "last": {
                        "end": "2026-11-19T04:00:00Z",
                        "status": "success",
                    }
                },
            }
        ],
    )
    monkeypatch.setattr(
        "routes.oxidized_api.get_oxidized_config",
        lambda _name: "hostname edge-router\n",
    )

    response = test_client_with_auth.get("/api/oxidized/status")

    assert response.status_code == 200
    assert response.json[0]["status"] == "success"
    assert Node.get_by_name(node.name).last_status == "success"
    assert "SUCCESS" in activity_log.read_text(encoding="utf-8")


def test_scheduled_backup_with_empty_config_is_logged_as_failed(
    test_client_with_auth, monkeypatch, tmp_path
):
    node = _create_node()
    activity_log = tmp_path / "activity.log"
    monkeypatch.setattr(
        activity_log_service, "ACTIVITY_LOG_FILE", str(activity_log)
    )
    monkeypatch.setattr(
        "routes.oxidized_api.get_oxidized_nodes_status",
        lambda: [
            {
                "name": node.name,
                "stats": {
                    "last": {
                        "end": "2026-11-19T04:01:00Z",
                        "status": "success",
                    }
                },
            }
        ],
    )
    monkeypatch.setattr(
        "routes.oxidized_api.get_oxidized_config",
        lambda _name: "",
    )

    response = test_client_with_auth.get("/api/oxidized/status")

    assert response.status_code == 200
    assert response.json[0]["status"] == "failed"
    assert Node.get_by_name(node.name).last_status == "failed"
    assert "FAILED" in activity_log.read_text(encoding="utf-8")


def test_scheduled_dict_status_prefers_completion_and_avoids_duplicate_logs(
    test_client_with_auth, monkeypatch, tmp_path
):
    node = _create_node()
    activity_log = tmp_path / "activity.log"
    monkeypatch.setattr(
        activity_log_service, "ACTIVITY_LOG_FILE", str(activity_log)
    )
    monkeypatch.setattr(
        "routes.oxidized_api.get_oxidized_nodes_status",
        lambda: {
            node.name: {
                "status": "success",
                "stats": {
                    "last": {
                        "end": "2026-11-19 04:01:00 UTC",
                        "status": "no_connection",
                    }
                },
            }
        },
    )
    monkeypatch.setattr(
        "routes.oxidized_api.get_oxidized_config",
        lambda _name: "hostname edge-router\n",
    )

    first_response = test_client_with_auth.get("/api/oxidized/status")
    second_response = test_client_with_auth.get("/api/oxidized/status")

    saved_node = Node.get_by_name(node.name)
    log_entries = activity_log_service.read_entries(limit=10)
    assert first_response.status_code == second_response.status_code == 200
    assert first_response.json[node.name]["status"] == "no_connection"
    assert second_response.json[node.name]["status"] == "no_connection"
    assert saved_node.last_backup == "2026-11-19T04:01:00+00:00"
    assert saved_node.last_status == "no_connection"
    assert len(log_entries) == 1
    assert log_entries[0]["status"] == "FAILED"


def test_background_watcher_uses_scheduled_result_reconciliation(
    monkeypatch, tmp_path
):

    node = _create_node()
    monkeypatch.setattr(
        activity_log_service, "ACTIVITY_LOG_FILE", str(tmp_path / "activity.log")
    )
    monkeypatch.setattr(
        "routes.oxidized_api.get_oxidized_nodes_status",
        lambda: [
            {
                "name": node.name,
                "stats": {
                    "last": {
                        "end": "2026-11-19T04:00:00Z",
                        "status": "success",
                    }
                },
            }
        ],
    )
    monkeypatch.setattr(
        "routes.oxidized_api.get_oxidized_config",
        lambda _name: "hostname edge-router\n",
    )

    from routes.oxidized_api import poll_oxidized_status_once

    poll_oxidized_status_once()

    saved_node = Node.get_by_name(node.name)
    assert saved_node.last_backup == "2026-11-19T04:00:00+00:00"
    assert saved_node.last_status == "success"
    assert activity_log_service.read_entries(limit=1)[0]["status"] == "SUCCESS"


def test_status_refresh_preserves_manual_failure_without_new_completion(
    test_client_with_auth, monkeypatch
):
    node = _create_node()
    node.last_backup = "2026-11-19T04:00:00+00:00"
    node.last_status = "failed"
    node.save()
    monkeypatch.setattr(
        "routes.oxidized_api.get_oxidized_nodes_status",
        lambda: [
            {
                "name": node.name,
                "stats": {
                    "last": {
                        "end": "2026-11-19T04:00:00Z",
                        "status": "success",
                    }
                },
            }
        ],
    )
    monkeypatch.setattr(
        "routes.oxidized_api.get_oxidized_config",
        lambda _name: "hostname edge-router\n",
    )

    response = test_client_with_auth.get("/api/oxidized/status")

    assert response.status_code == 200
    assert response.json[0]["status"] == "failed"
    assert Node.get_by_name(node.name).last_status == "failed"


def test_status_refresh_preserves_manual_timeout_without_any_completion(
    test_client_with_auth, monkeypatch
):
    node = _create_node()
    node.last_status = "failed"
    node.save()
    monkeypatch.setattr(
        "routes.oxidized_api.get_oxidized_nodes_status",
        lambda: [
            {
                "name": node.name,
                "status": "success",
                "stats": {"last": {"status": "success"}},
            }
        ],
    )
    monkeypatch.setattr(
        "routes.oxidized_api.get_oxidized_config",
        lambda _name: "hostname edge-router\n",
    )

    response = test_client_with_auth.get("/api/oxidized/status")

    assert response.status_code == 200
    assert response.json[0]["status"] == "failed"
    assert Node.get_by_name(node.name).last_status == "failed"


def test_diff_normalizes_empty_and_iso_epochs(test_client_with_auth, monkeypatch):
    received_epochs = []

    def get_version_config(_node_name, _oid, epoch=None):
        received_epochs.append(epoch)
        return "hostname edge-router\n"

    monkeypatch.setattr(
        "routes.oxidized_api.get_oxidized_version_config", get_version_config
    )

    response = test_client_with_auth.get(
        "/api/oxidized/node/edge-router/diff"
        "?oid1=first&oid2=second&epoch1=&epoch2=2026-01-02T03:04:05Z"
    )

    assert response.status_code == 200
    assert received_epochs == [None, 1767323045]


def test_compare_groups_replacements_as_modified_and_keeps_rows_aligned():
    from routes.oxidized_api import _compare_configurations

    lines, stats = _compare_configurations(
        "first\nold setting\nmiddle\nold extra\nlast\n",
        "first\nnew setting\nmiddle\nnew extra\nlast\nadded\n",
    )

    assert stats == {
        "same": 3,
        "added": 1,
        "removed": 0,
        "changed": 2,
        "equal": 3,
        "insert": 1,
        "delete": 0,
    }
    assert [line["type"] for line in lines] == [
        "equal",
        "modified",
        "equal",
        "modified",
        "equal",
        "insert",
    ]
    assert lines[1]["old_content"] == "old setting"
    assert lines[1]["new_content"] == "new setting"
    assert (lines[1]["old_line"], lines[1]["new_line"]) == (2, 2)
    assert (lines[5]["old_line"], lines[5]["new_line"]) == (None, 6)


def test_compare_classifies_unpaired_replacement_lines_as_additions_and_removals():
    from routes.oxidized_api import _compare_configurations

    lines, stats = _compare_configurations(
        "first\nold setting\nold extra\nlast\n",
        "first\nnew setting\nnew extra\nnewer extra\nlast\n",
    )

    assert stats["same"] == 2
    assert stats["changed"] == 2
    assert stats["added"] == 1
    assert stats["removed"] == 0
    assert [line["type"] for line in lines] == [
        "equal",
        "modified",
        "modified",
        "insert",
        "equal",
    ]
    assert (lines[3]["old_line"], lines[3]["new_line"]) == (None, 4)


def test_compare_keeps_unrelated_replacement_lines_as_delete_and_insert():
    from routes.oxidized_api import _compare_configurations

    lines, stats = _compare_configurations(
        "interface Ethernet1/1\n shutdown\n spanning-tree portfast\nend\n",
        "interface Ethernet1/1\n description uplink\n switchport trunk allowed vlan 10\nend\n",
    )

    assert stats["changed"] == 0
    assert stats["removed"] == 2
    assert stats["added"] == 2
    assert [line["type"] for line in lines] == [
        "equal",
        "delete",
        "insert",
        "delete",
        "insert",
        "equal",
    ]
    assert lines[1]["old_content"] == " shutdown"
    assert lines[1]["new_line"] is None
    assert lines[2]["old_line"] is None
    assert lines[2]["new_content"] == " description uplink"


def test_compare_pairs_similar_commands_as_modified():
    from routes.oxidized_api import _compare_configurations

    lines, stats = _compare_configurations(
        "interface Ethernet1/1\n description old uplink\n switchport access vlan 10\nend\n",
        "interface Ethernet1/1\n description new uplink\n switchport access vlan 20\nend\n",
    )

    assert stats["changed"] == 2
    assert stats["added"] == 0
    assert stats["removed"] == 0
    assert [line["type"] for line in lines] == [
        "equal",
        "modified",
        "modified",
        "equal",
    ]


def test_compare_delete_rows_include_same_height_placeholder_data():
    from routes.oxidized_api import _compare_configurations

    lines, stats = _compare_configurations(
        "first\nremoved one\nremoved two\nlast\n",
        "first\nlast\n",
    )

    assert stats["removed"] == 2
    assert [line["type"] for line in lines] == [
        "equal",
        "delete",
        "delete",
        "equal",
    ]
    assert all(
        line["old_line"] is not None
        and line["new_line"] is None
        and line["new_content"] == ""
        for line in lines[1:3]
    )


def test_activity_log_exposes_new_counts_and_parses_legacy_lines(tmp_path, monkeypatch):
    from services import activity_log_service

    log_path = tmp_path / "activity.log"
    monkeypatch.setattr(activity_log_service, "ACTIVITY_LOG_FILE", str(log_path))
    log_path.write_text(
        "2026-11-18T10:00:00 | old-device | 192.0.2.1 | SUCCESS | +2 -1\n",
        encoding="utf-8",
    )

    activity_log_service.append_entry(
        "router",
        "192.0.2.2",
        "SUCCESS",
        insert=1,
        delete=2,
        changed=3,
        timestamp="2026-11-19T10:00:00",
    )

    entries = activity_log_service.read_entries()
    assert entries[0]["added"] == entries[0]["insert"] == 1
    assert entries[0]["removed"] == entries[0]["delete"] == 2
    assert entries[0]["changed"] == 3
    assert entries[1]["added"] == entries[1]["insert"] == 2
    assert entries[1]["removed"] == entries[1]["delete"] == 1
    assert entries[1]["changed"] is None


def test_activity_log_parses_failed_and_no_change_entries(tmp_path, monkeypatch):
    from services import activity_log_service

    log_path = tmp_path / "activity.log"
    monkeypatch.setattr(activity_log_service, "ACTIVITY_LOG_FILE", str(log_path))
    activity_log_service.append_entry("failed-device", status="FAILED")
    activity_log_service.append_entry("unchanged-device", status="SUCCESS", insert=0, delete=0)

    entries = activity_log_service.read_entries()
    assert entries[0]["added"] == entries[0]["removed"] == entries[0]["changed"] == 0
    assert entries[1]["added"] is None
    assert entries[1]["removed"] is None
    assert entries[1]["changed"] is None


def test_activity_log_get_is_read_only_and_does_not_backfill_on_login(
    test_client_with_auth, monkeypatch, tmp_path
):
    _create_node()
    activity_log = tmp_path / "activity.log"
    monkeypatch.setattr(
        activity_log_service, "ACTIVITY_LOG_FILE", str(activity_log)
    )

    def fail_if_called(*_args, **_kwargs):
        raise AssertionError("GET /api/activity-log must not read Git history")

    monkeypatch.setattr(
        "routes.oxidized_api.get_oxidized_version_history", fail_if_called
    )
    monkeypatch.setattr(
        "routes.oxidized_api.get_oxidized_version_config", fail_if_called
    )

    response = test_client_with_auth.get("/api/activity-log")

    assert response.status_code == 200
    assert response.json["entries"] == []
    assert activity_log_service.read_entries(limit=20) == []


def test_versions_alias_returns_history(test_client_with_auth, monkeypatch):
    monkeypatch.setattr(
        "routes.oxidized_api.get_oxidized_version_history",
        lambda _name: [{"oid": "latest", "time": "2026-11-23T00:00:00Z"}],
    )

    response = test_client_with_auth.get("/api/oxidized/node/edge-router/versions")

    assert response.status_code == 200
    assert response.json[0]["oid"] == "latest"


def test_status_falls_back_to_last_known_database_status_when_oxidized_fails(
    test_client_with_auth, monkeypatch
):
    node = _create_node()
    node.last_status = "success"
    node.last_backup = "2026-11-23T00:00:00+00:00"
    node.save()
    monkeypatch.setattr(
        "routes.oxidized_api.get_oxidized_nodes_status", lambda: []
    )

    response = test_client_with_auth.get("/api/oxidized/status")

    assert response.status_code == 200
    assert response.json == [
        {
            "name": node.name,
            "ip": node.ip,
            "status": "success",
            "last": {"end": "2026-11-23T00:00:00+00:00", "status": "success"},
            "stale": True,
        }
    ]
    assert Node.get_by_name(node.name).last_status == "success"


def test_activity_log_drops_entries_older_than_retention(tmp_path, monkeypatch):
    from datetime import datetime, timedelta, timezone

    activity_log = tmp_path / "activity.log"
    monkeypatch.setattr(
        activity_log_service, "ACTIVITY_LOG_FILE", str(activity_log)
    )
    monkeypatch.setattr(activity_log_service, "RETENTION_DAYS", 7)
    now = datetime.now(timezone.utc)
    old_utc = (now - timedelta(days=8)).isoformat(timespec="seconds")
    old_local = (
        (datetime.now() - timedelta(days=10)).isoformat(timespec="seconds")
    )
    recent = (now - timedelta(days=2)).isoformat(timespec="seconds")
    activity_log.write_text(
        f"{old_utc} | n1 | 192.0.2.1 | SUCCESS | no change\n"
        f"{old_local} | n2 | 192.0.2.2 | FAILED | -\n"
        f"{recent} | n3 | 192.0.2.3 | SUCCESS | +1 -0\n",
        encoding="utf-8",
    )

    entries = activity_log_service.read_entries(limit=20)

    assert [entry["name"] for entry in entries] == ["n3"]
    assert activity_log.read_text(encoding="utf-8").count("\n") == 1


def _patch_history(monkeypatch, history, configs):
    monkeypatch.setattr(
        "routes.oxidized_api.get_oxidized_version_history", lambda _name: history
    )
    monkeypatch.setattr(
        "routes.oxidized_api.get_oxidized_version_config",
        lambda _name, oid, _epoch=None: configs[oid],
    )


def test_diff_stats_compare_this_runs_version_with_the_previous_one(monkeypatch):
    from routes.oxidized_api import _latest_backup_diff_stats

    _patch_history(
        monkeypatch,
        [
            {"oid": "v5", "time": "2026-12-22T10:00:30+00:00"},
            {"oid": "v4", "time": "2026-12-22T08:00:30+00:00"},
        ],
        {
            "v4": "hostname sw\nswitchport access vlan 10\nshutdown\n",
            "v5": "hostname sw\nswitchport access vlan 20\nswitchport voice vlan 30\nno shutdown\n",
        },
    )

    stats = _latest_backup_diff_stats(
        "sw",
        completed_at="2026-12-22T10:00:40+00:00",
        started_at="2026-12-22T10:00:00+00:00",
    )

    from routes.oxidized_api import _compare_configurations

    _, expected = _compare_configurations(
        "hostname sw\nswitchport access vlan 10\nshutdown\n",
        "hostname sw\nswitchport access vlan 20\nswitchport voice vlan 30\nno shutdown\n",
    )
    assert stats == {
        "added": expected["added"],
        "removed": expected["removed"],
        "changed": expected["changed"],
        "_resolved": True,
    }


def test_diff_stats_report_no_change_when_run_stored_no_new_version(monkeypatch):
    from routes.oxidized_api import _latest_backup_diff_stats

    # Newest stored version is from the earlier run (08:00); the 10:00 run
    # found no change, so it must not repeat the 08:00 counts.
    _patch_history(
        monkeypatch,
        [
            {"oid": "v5", "time": "2026-12-22T08:00:30+00:00"},
            {"oid": "v4", "time": "2026-12-22T06:00:30+00:00"},
        ],
        {"v4": "a\n", "v5": "a\nb\n"},
    )

    stats = _latest_backup_diff_stats(
        "sw",
        completed_at="2026-12-22T10:00:40+00:00",
        started_at="2026-12-22T10:00:00+00:00",
    )

    # Not final yet: Git may still receive this run's version.
    assert stats == {"added": 0, "removed": 0, "changed": 0, "_resolved": False}


def test_late_git_version_updates_log_row_and_notifies_with_real_counts(
    monkeypatch, tmp_path
):
    import routes.oxidized_api as ox

    monkeypatch.setattr(
        activity_log_service, "ACTIVITY_LOG_FILE", str(tmp_path / "activity.log")
    )
    monkeypatch.setattr(ox, "_pending_diff_checks", [])
    sent = []
    monkeypatch.setattr(
        ox.notification_service,
        "notify_backup_result",
        lambda *a, **kw: sent.append(kw),
    )
    old_version = {"oid": "v4", "time": "2026-12-22T08:00:30+00:00"}
    older = {"oid": "v3", "time": "2026-12-22T06:00:30+00:00"}
    new_version = {"oid": "v5", "time": "2026-12-22T10:00:45+00:00"}
    configs = {
        "v3": "a\n",
        "v4": "a\nb\n",
        "v5": "a\nb\nc\nd\n",
    }
    history = [old_version, older]  # Git has not received v5 yet
    monkeypatch.setattr(ox, "get_oxidized_version_history", lambda _n: list(history))
    monkeypatch.setattr(
        ox, "get_oxidized_version_config", lambda _n, oid, _e=None: configs[oid]
    )

    ox._log_backup_success(
        "sw1", "192.0.2.1", "2026-12-22T10:00:40+00:00",
        "2026-12-22T10:00:00+00:00", "scheduled",
    )
    first = activity_log_service.read_entries(limit=5)[0]
    assert (first["added"], first["changed"]) == (0, 0)
    assert sent == []  # notification waits for the final counts
    assert len(ox._pending_diff_checks) == 1

    history.insert(0, new_version)  # the commit lands
    ox._resolve_pending_diffs()

    entries = activity_log_service.read_entries(limit=5)
    assert len(entries) == 1
    assert entries[0]["added"] == 2
    assert entries[0]["status"] == "SUCCESS"
    assert sent and sent[0]["added"] == 2
    assert ox._pending_diff_checks == []


def test_pending_diff_expires_as_no_change(monkeypatch, tmp_path):
    import routes.oxidized_api as ox

    monkeypatch.setattr(
        activity_log_service, "ACTIVITY_LOG_FILE", str(tmp_path / "activity.log")
    )
    monkeypatch.setattr(ox, "_pending_diff_checks", [])
    monkeypatch.setattr(ox, "PENDING_DIFF_MAX_AGE_SECONDS", 0)
    sent = []
    monkeypatch.setattr(
        ox.notification_service, "notify_backup_result", lambda *a, **kw: sent.append(kw)
    )
    history = [
        {"oid": "v4", "time": "2026-12-22T08:00:30+00:00"},
        {"oid": "v3", "time": "2026-12-22T06:00:30+00:00"},
    ]
    monkeypatch.setattr(ox, "get_oxidized_version_history", lambda _n: history)

    ox._log_backup_success(
        "sw1", "192.0.2.1", "2026-12-22T10:00:40+00:00",
        "2026-12-22T10:00:00+00:00", "scheduled",
    )
    ox._resolve_pending_diffs()

    entry = activity_log_service.read_entries(limit=1)[0]
    assert (entry["added"], entry["removed"], entry["changed"]) == (0, 0, 0)
    assert sent and sent[0]["added"] == 0
    assert ox._pending_diff_checks == []
