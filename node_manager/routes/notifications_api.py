"""
Notifications API - configure Slack / Telegram / Email backup alerts.

Admin only: these settings hold webhook URLs, bot tokens and SMTP passwords.
"""
from flask import Blueprint, jsonify, request

from routes.auth import admin_required
from services import notification_service

notifications_bp = Blueprint("notifications", __name__)


@notifications_bp.route("/api/notifications/settings", methods=["GET"])
@admin_required
def get_notification_settings():
    return jsonify(
        {
            "success": True,
            "settings": notification_service.get_public_settings(),
            # Lets the UI list placeholders and render a live preview.
            "template_help": {
                "fields": list(notification_service.TEMPLATE_FIELDS),
                "default_template": notification_service.DEFAULT_TEMPLATE,
                "default_subject": notification_service.DEFAULT_EMAIL_SUBJECT,
                "sample": notification_service.sample_values(),
            },
        }
    )


@notifications_bp.route("/api/notifications/settings", methods=["PUT", "POST"])
@admin_required
def save_notification_settings():
    try:
        settings = notification_service.save_settings(request.get_json(silent=True))
    except ValueError as exc:
        return jsonify({"success": False, "error": str(exc)}), 400
    return jsonify({"success": True, "settings": settings})


@notifications_bp.route("/api/notifications/test/<channel>", methods=["POST"])
@admin_required
def send_test_notification(channel):
    try:
        notification_service.send_test(channel)
    except notification_service.NotificationError as exc:
        return jsonify({"success": False, "error": str(exc)}), 400
    except Exception:
        return jsonify({"success": False, "error": "Failed to send test notification"}), 500
    return jsonify({"success": True})


@notifications_bp.route(
    "/api/notifications/<channel>/<field>", methods=["DELETE"]
)
@admin_required
def clear_notification_secret(channel, field):
    try:
        settings = notification_service.clear_secret(channel, field)
    except ValueError as exc:
        return jsonify({"success": False, "error": str(exc)}), 400
    return jsonify({"success": True, "settings": settings})
