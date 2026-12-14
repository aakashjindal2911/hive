"""HTTP layer: the JSON API, and the single-page interface that is built on that same API."""
from __future__ import annotations

import argparse
import logging

from flask import Flask, Response, jsonify, request, send_from_directory
from werkzeug.exceptions import HTTPException

from . import __version__, render, webhook
from . import agents as team
from .config import Config, load
from .demo import DemoLLM
from .engine import Conflict, Engine
from .llm import OpenRouter
from .store import Store

log = logging.getLogger("hive.server")

MIN_BRIEF, MAX_BRIEF = 15, 6000
MAX_FIELD = 2000
CONTENT_SECURITY_POLICY = (
    "default-src 'self'; script-src 'self'; connect-src 'self'; img-src 'self' data:; "
    "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
    "font-src 'self' https://fonts.gstatic.com; "
    "object-src 'none'; base-uri 'none'; form-action 'self'"
)


class ApiError(Exception):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


def _piece_view(piece: dict, full: bool) -> dict:
    agent = team.specialist(piece["agent"])
    view = {
        "agent": agent.key,
        "name": agent.name,
        "title": agent.deliverable,
        "channel": agent.channel or agent.deliverable,
        "status": piece["status"],
        "approved": piece["approved"],
    }
    if full:
        view.update(
            words=render.word_count(piece["content"]),
            content=piece["content"],
            html=render.to_html(piece["content"]),
            assignment=piece["assignment"],
            review=piece["review"],
            revisions=piece["revisions"],
            model=piece["model"],
            error=piece["error"],
            updated_at=piece["updated_at"],
        )
    return view


def _campaign_view(campaign: dict, full: bool = True) -> dict:
    view = {key: campaign[key] for key in
            ("id", "title", "brief", "channels", "status", "stage", "error", "created_at", "finished_at")}
    if full:
        plan = campaign["strategy"]
        view["strategy"] = {k: v for k, v in plan.items() if k != "assignments"} if plan else None
        view["review_summary"] = campaign["review_summary"]
    view["deliverables"] = [_piece_view(piece, full) for piece in campaign["deliverables"]]
    return view


def create_app(config: Config, llm=None) -> Flask:
    store = Store(config.db_path)
    interrupted = store.fail_interrupted()
    if interrupted:
        log.warning("Marked %d campaign(s) that were running at the last shutdown as failed", interrupted)
    llm = llm or (DemoLLM() if config.demo else OpenRouter(config))

    def on_finish(campaign: dict) -> None:
        llm.forget_status()
        url = store.get_setting("webhook_url", "")
        if url:
            store.set_setting("webhook_last", webhook.deliver(url, webhook.campaign_event(campaign)))

    engine = Engine(store, llm, on_finish=on_finish)
    app = Flask(__name__, static_folder="static", static_url_path="/static")
    app.config["SEND_FILE_MAX_AGE_DEFAULT"] = 0
    app.config["MAX_CONTENT_LENGTH"] = 64 * 1024
    app.json.sort_keys = False
    app.extensions["hive"] = {"store": store, "engine": engine, "llm": llm}

    # helpers ----------------------------------------------------------------

    def body() -> dict:
        # Requiring a JSON content type also stops other websites from posting forms to this API.
        data = request.get_json(silent=True)
        if not isinstance(data, dict):
            raise ApiError("Send a JSON object with the header Content-Type: application/json.")
        return data

    def text_field(data: dict, key: str, limit: int = MAX_FIELD) -> str:
        value = data.get(key, "")
        if not isinstance(value, str):
            raise ApiError(f"'{key}' must be text.")
        value = value.strip()
        if len(value) > limit:
            raise ApiError(f"'{key}' is too long. Keep it under {limit} characters.")
        return value

    def find_campaign(campaign_id: str) -> dict:
        campaign = store.get_campaign(campaign_id)
        if campaign is None:
            raise ApiError("There is no campaign with that id.", 404)
        return campaign

    def find_piece(campaign: dict, agent_key: str) -> dict:
        piece = next((p for p in campaign["deliverables"] if p["agent"] == agent_key), None)
        if piece is None:
            raise ApiError("This campaign has no piece from that specialist.", 404)
        return piece

    def ensure_can_launch(channels: list[str]) -> None:
        info = llm.status()
        if info["key"] == "missing":
            raise ApiError("No API key is set. Add OPENROUTER_API_KEY to the .env file and restart Hive.", 503)
        if info["key"] == "invalid":
            raise ApiError("OpenRouter rejected the API key. Check OPENROUTER_API_KEY in the .env file.", 503)
        daily = info.get("daily") or {}
        needed = len(channels) + 2
        if config.free_models_only and isinstance(daily.get("remaining"), int) and daily["remaining"] < needed:
            raise ApiError(
                f"This campaign needs at least {needed} AI requests, and {daily['remaining']} of today's "
                f"{daily.get('limit')} free requests are left. The allowance resets daily.", 429)

    # errors and headers -------------------------------------------------------

    @app.errorhandler(ApiError)
    def api_error(exc: ApiError):
        return jsonify(error=str(exc)), exc.status

    @app.errorhandler(Conflict)
    def conflict(exc: Conflict):
        return jsonify(error=str(exc)), 409

    @app.errorhandler(HTTPException)
    def http_error(exc: HTTPException):
        if request.path.startswith("/api/"):
            return jsonify(error=exc.description), exc.code
        return exc

    @app.errorhandler(Exception)
    def unexpected(exc: Exception):
        log.exception("Unhandled error on %s %s", request.method, request.path)
        return jsonify(error="Hive hit an unexpected error. The server log has the details."), 500

    @app.after_request
    def secure(response):
        response.headers["Content-Security-Policy"] = CONTENT_SECURITY_POLICY
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        if request.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        return response

    # interface --------------------------------------------------------------

    @app.get("/")
    def index():
        return send_from_directory(app.static_folder, "index.html")

    # reference data -----------------------------------------------------------

    @app.get("/api/status")
    def status():
        profile = store.get_setting("profile", {})
        return jsonify(version=__version__, demo=config.demo, company=profile.get("company", ""),
                       free_models_only=config.free_models_only, **llm.status())

    @app.get("/api/agents")
    def agents():
        def view(agent: team.Agent) -> dict:
            return {"key": agent.key, "name": agent.name, "role": agent.role,
                    "deliverable": agent.deliverable, "channel": agent.channel or agent.deliverable}

        return jsonify(chief=view(team.CHIEF), reviewer=view(team.REVIEWER),
                       specialists=[view(agent) for agent in team.SPECIALISTS.values()])

    # company profile ----------------------------------------------------------

    @app.get("/api/profile")
    def get_profile():
        saved = store.get_setting("profile", {})
        return jsonify({key: saved.get(key, "") for key in team.PROFILE_FIELDS})

    @app.put("/api/profile")
    def put_profile():
        data = body()
        profile = {key: text_field(data, key) for key in team.PROFILE_FIELDS}
        store.set_setting("profile", profile)
        return jsonify(profile)

    # webhook ------------------------------------------------------------------

    def webhook_view() -> dict:
        return {"url": store.get_setting("webhook_url", ""), "last": store.get_setting("webhook_last")}

    @app.get("/api/webhook")
    def get_webhook():
        return jsonify(webhook_view())

    @app.put("/api/webhook")
    def put_webhook():
        url = text_field(body(), "url", 500)
        if url and not webhook.is_valid_url(url):
            raise ApiError("Enter a full web address that starts with http:// or https://.")
        store.set_setting("webhook_url", url)
        return jsonify(webhook_view())

    @app.post("/api/webhook/test")
    def test_webhook():
        url = store.get_setting("webhook_url", "")
        if not url:
            raise ApiError("Save a webhook address first.")
        store.set_setting("webhook_last", webhook.deliver(url, {"event": "webhook.test", "message": "Hive can reach this address."}))
        return jsonify(webhook_view())

    # campaigns ----------------------------------------------------------------

    @app.get("/api/campaigns")
    def list_campaigns():
        return jsonify(campaigns=[_campaign_view(c, full=False) for c in store.list_campaigns()])

    @app.post("/api/campaigns")
    def create_campaign():
        data = body()
        brief = text_field(data, "brief", MAX_BRIEF)
        if len(brief) < MIN_BRIEF:
            raise ApiError("Describe what you are launching in at least a sentence.")
        channels = data.get("channels", list(team.SPECIALISTS))
        if (not isinstance(channels, list) or not channels or len(set(channels)) != len(channels)
                or any(key not in team.SPECIALISTS for key in channels)):
            raise ApiError("'channels' must list one or more of: " + ", ".join(team.SPECIALISTS) + ".")
        channels = [key for key in team.SPECIALISTS if key in channels]
        ensure_can_launch(channels)
        campaign_id = store.create_campaign(brief, channels)
        engine.start(campaign_id)
        return jsonify(_campaign_view(find_campaign(campaign_id))), 202

    @app.get("/api/campaigns/<campaign_id>")
    def get_campaign(campaign_id: str):
        return jsonify(_campaign_view(find_campaign(campaign_id)))

    @app.delete("/api/campaigns/<campaign_id>")
    def delete_campaign(campaign_id: str):
        if find_campaign(campaign_id)["status"] == "running":
            raise ApiError("The campaign is still running. Wait for it to finish.", 409)
        store.delete_campaign(campaign_id)
        return "", 204

    @app.get("/api/campaigns/<campaign_id>/export.md")
    def export_campaign(campaign_id: str):
        campaign = find_campaign(campaign_id)
        filename = f"hive-{render.slug(campaign['title'])}.md"
        return Response(render.campaign_markdown(campaign), mimetype="text/markdown",
                        headers={"Content-Disposition": f'attachment; filename="{filename}"'})

    @app.post("/api/campaigns/<campaign_id>/deliverables/<agent_key>/revise")
    def revise(campaign_id: str, agent_key: str):
        find_piece(find_campaign(campaign_id), agent_key)
        accepted = engine.request_changes(campaign_id, agent_key, text_field(body(), "feedback"))
        return jsonify(_campaign_view(accepted)), 202

    @app.put("/api/campaigns/<campaign_id>/deliverables/<agent_key>/approval")
    def approval(campaign_id: str, agent_key: str):
        piece = find_piece(find_campaign(campaign_id), agent_key)
        approved = body().get("approved")
        if not isinstance(approved, bool):
            raise ApiError("'approved' must be true or false.")
        if piece["status"] != "ready" or not piece["content"]:
            raise ApiError("Only a finished piece can be approved.", 409)
        store.update_deliverable(campaign_id, agent_key, approved=int(approved))
        return jsonify(_campaign_view(find_campaign(campaign_id)))

    return app


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="python app.py", description="Run the Hive server.")
    parser.add_argument("--host", default="127.0.0.1", help="address to listen on (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=5000, help="port to listen on (default: 5000)")
    parser.add_argument("--db", help="path of the SQLite file (default: hive.db in the project folder)")
    parser.add_argument("--demo", action="store_true",
                        help="use built-in sample content instead of calling AI models")
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    config = load(demo=args.demo, db_path=args.db)
    app = create_app(config)
    if not config.demo and not config.api_key:
        log.warning("OPENROUTER_API_KEY is not set, so campaigns cannot run. Add it to .env or start with --demo.")
    print(f"Hive is running at http://{args.host}:{args.port}" + (" in demo mode" if config.demo else ""), flush=True)

    from waitress import serve
    serve(app, host=args.host, port=args.port, threads=8, ident="Hive")
