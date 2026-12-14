"""Outgoing webhook: tell another system when a campaign finishes."""
from __future__ import annotations

import logging

import requests

from . import agents as team
from .store import now

log = logging.getLogger("hive.webhook")


def is_valid_url(url: str) -> bool:
    return url.startswith(("http://", "https://")) and len(url) <= 500 and " " not in url


def campaign_event(campaign: dict) -> dict:
    return {
        "event": f"campaign.{'completed' if campaign['status'] == 'complete' else 'failed'}",
        "campaign": {
            "id": campaign["id"],
            "title": campaign["title"],
            "status": campaign["status"],
            "brief": campaign["brief"],
            "strategy": campaign["strategy"],
            "review_summary": campaign["review_summary"],
            "error": campaign["error"],
            "created_at": campaign["created_at"],
            "finished_at": campaign["finished_at"],
            "deliverables": [
                {
                    "agent": piece["agent"],
                    "title": team.specialist(piece["agent"]).deliverable,
                    "status": piece["status"],
                    "content": piece["content"],
                }
                for piece in campaign["deliverables"]
            ],
        },
    }


def deliver(url: str, payload: dict, post=requests.post) -> dict:
    """POST the payload as JSON. Returns what happened instead of raising."""
    result = {"at": now(), "ok": False, "detail": ""}
    try:
        response = post(url, json=payload, timeout=10, headers={"User-Agent": "Hive-Webhook/1"})
        result["ok"] = 200 <= response.status_code < 300
        result["detail"] = f"HTTP {response.status_code}"
    except requests.RequestException as exc:
        result["detail"] = f"Could not reach the address ({type(exc).__name__})"
    if not result["ok"]:
        log.warning("Webhook delivery to %s failed: %s", url, result["detail"])
    return result
