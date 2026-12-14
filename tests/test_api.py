import json
from uuid import uuid4
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from hive.config import Config
from hive.llm import OpenRouter
from hive.server import create_app
from hive.store import Store

from .conftest import BRIEF, PROFILE, ScriptedLLM, wait_until
from .test_llm import FakeResponse, unreachable


@pytest.fixture
def llm():
    return ScriptedLLM()


@pytest.fixture
def client(config, llm):
    return create_app(config, llm=llm).test_client()


def launch(client, **body):
    response = client.post("/api/campaigns", json={"brief": BRIEF, **body})
    assert response.status_code == 202, response.get_json()
    return response.get_json()["id"]


def finished(client, campaign_id):
    def settled():
        data = client.get(f"/api/campaigns/{campaign_id}").get_json()
        busy = data["status"] == "running" or any(
            piece["status"] in ("writing", "revising") for piece in data["deliverables"])
        return None if busy else data

    return wait_until(settled)


def test_the_interface_is_served_with_a_strict_content_policy(client):
    response = client.get("/")
    assert response.status_code == 200 and b"<title>Hive" in response.data
    policy = response.headers["Content-Security-Policy"]
    assert "script-src 'self'" in policy and "object-src 'none'" in policy


def test_launching_a_campaign_runs_it_to_completion(client):
    response = client.post("/api/campaigns", json={"brief": BRIEF})
    assert response.status_code == 202
    started = response.get_json()
    assert started["status"] == "running" and started["channels"] == ["content", "social", "email", "seo"]

    done = finished(client, started["id"])
    assert done["status"] == "complete"
    assert done["strategy"]["core_message"] and "assignments" not in done["strategy"]
    assert done["review_summary"]
    for piece in done["deliverables"]:
        assert piece["status"] == "ready" and piece["words"] > 20
        assert piece["html"].startswith("<h1>") and piece["content"].startswith("# ")
        assert piece["name"] and piece["title"] and piece["channel"]

    listed = client.get("/api/campaigns").get_json()["campaigns"]
    assert [c["id"] for c in listed] == [started["id"]]
    assert "content" not in listed[0]["deliverables"][0]
    assert response.headers["Cache-Control"] == "no-store"


def test_campaigns_can_be_limited_to_some_channels(client):
    done = finished(client, launch(client, channels=["seo", "email"]))
    assert [piece["agent"] for piece in done["deliverables"]] == ["email", "seo"]


@pytest.mark.parametrize("body, problem", [
    ({"brief": "too short"}, "at least a sentence"),
    ({"brief": BRIEF, "channels": ["print"]}, "'channels' must list"),
    ({"brief": BRIEF, "channels": []}, "'channels' must list"),
    ({"brief": 42}, "'brief' must be text"),
    ({"brief": "x" * 7000}, "too long"),
])
def test_bad_campaign_requests_are_explained(client, body, problem):
    response = client.post("/api/campaigns", json=body)
    assert response.status_code == 400 and problem in response.get_json()["error"]
    assert client.get("/api/campaigns").get_json()["campaigns"] == []


def test_requests_must_be_json(client):
    response = client.post("/api/campaigns", data="brief=" + BRIEF, content_type="text/plain")
    assert response.status_code == 400 and "Content-Type: application/json" in response.get_json()["error"]


def test_the_company_profile_is_saved_and_reaches_the_writers(client, llm):
    assert client.get("/api/profile").get_json()["company"] == ""
    saved = client.put("/api/profile", json={**PROFILE, "unknown": "dropped"})
    assert saved.status_code == 200 and saved.get_json() == PROFILE
    assert client.get("/api/status").get_json()["company"] == "Northwind Labs"

    finished(client, launch(client, channels=["email"]))
    assert "Company name: Northwind Labs" in llm.prompt("email")

    too_long = client.put("/api/profile", json={"voice": "x" * 2001})
    assert too_long.status_code == 400 and "too long" in too_long.get_json()["error"]


def test_a_piece_can_be_approved_and_unapproved(client):
    campaign_id = launch(client, channels=["content"])
    path = f"/api/campaigns/{campaign_id}/deliverables/content/approval"
    finished(client, campaign_id)

    approved = client.put(path, json={"approved": True}).get_json()
    assert approved["deliverables"][0]["approved"] is True
    assert client.put(path, json={"approved": False}).get_json()["deliverables"][0]["approved"] is False
    assert client.put(path, json={"approved": "yes"}).status_code == 400
    assert client.put(path.replace("content", "seo"), json={"approved": True}).status_code == 404


def test_requesting_changes_revises_the_piece(client, llm):
    campaign_id = launch(client, channels=["email"])
    finished(client, campaign_id)
    path = f"/api/campaigns/{campaign_id}/deliverables/email/revise"

    assert client.post(path, json={"feedback": ""}).status_code == 409
    response = client.post(path, json={"feedback": "Cut every email to 80 words."})
    assert response.status_code == 202
    assert response.get_json()["deliverables"][0]["status"] == "revising"

    email = finished(client, campaign_id)["deliverables"][0]
    assert (email["status"], email["revisions"]) == ("ready", 1)
    assert "Cut every email to 80 words." in llm.prompt("email:revise")


def test_export_is_one_markdown_document(client):
    campaign_id = launch(client)
    finished(client, campaign_id)
    response = client.get(f"/api/campaigns/{campaign_id}/export.md")
    text = response.get_data(as_text=True)
    assert response.mimetype == "text/markdown"
    assert 'filename="hive-demo-we-are-launching-relay.md"' in response.headers["Content-Disposition"]
    assert text.startswith("# Demo: We are launching Relay\n")
    for heading in ("## Brief", "## Strategy", "# Content plan", "# Social media pack",
                    "# Email sequence", "# SEO brief", "## Brand review"):
        assert heading in text
    assert "**Social media pack: changes requested**" in text


def test_a_campaign_can_be_deleted(client):
    campaign_id = launch(client, channels=["seo"])
    finished(client, campaign_id)
    assert client.delete(f"/api/campaigns/{campaign_id}").status_code == 204
    missing = client.get(f"/api/campaigns/{campaign_id}")
    assert missing.status_code == 404 and missing.get_json()["error"] == "There is no campaign with that id."


def test_unknown_api_paths_answer_in_json(client):
    response = client.get("/api/nope")
    assert response.status_code == 404 and "error" in response.get_json()


def test_model_output_cannot_inject_html(config):
    hostile = '# Plan\n\n<script>alert(1)</script>\n\n<img src=x onerror="alert(2)">\n\n[click](javascript:alert(3))'
    client = create_app(config, llm=ScriptedLLM({"content": hostile})).test_client()
    html = finished(client, launch(client, channels=["content"]))["deliverables"][0]["html"]
    assert "<h1>Plan</h1>" in html
    assert "<script" not in html and "<img" not in html and 'href="javascript:' not in html
    assert "&lt;script&gt;" in html


def test_agents_endpoint_lists_the_team(client):
    team = client.get("/api/agents").get_json()
    assert team["chief"]["name"] == "Chief of Staff" and team["reviewer"]["name"] == "Brand Voice Guardian"
    assert [agent["key"] for agent in team["specialists"]] == ["content", "social", "email", "seo"]


@pytest.fixture
def receiver():
    received = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            received.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
            self.send_response(204)
            self.end_headers()

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}/hook", received
    server.shutdown()


def test_the_webhook_receives_a_test_event_and_finished_campaigns(client, receiver):
    url, received = receiver
    assert client.post("/api/webhook/test").status_code == 400
    assert client.put("/api/webhook", json={"url": "not a url"}).status_code == 400
    assert client.put("/api/webhook", json={"url": url}).get_json()["url"] == url

    tested = client.post("/api/webhook/test").get_json()
    assert tested["last"]["ok"] is True and tested["last"]["detail"] == "HTTP 204"
    assert received[0]["event"] == "webhook.test"

    campaign_id = launch(client, channels=["content", "seo"])
    finished(client, campaign_id)
    wait_until(lambda: len(received) == 2)
    event = received[1]
    assert event["event"] == "campaign.completed" and event["campaign"]["id"] == campaign_id
    assert [(p["title"], p["status"]) for p in event["campaign"]["deliverables"]] == [
        ("Content plan", "ready"), ("SEO brief", "ready")]
    assert event["campaign"]["deliverables"][0]["content"].startswith("# Content plan")


def test_an_unreachable_webhook_is_reported_not_raised(client):
    client.put("/api/webhook", json={"url": "http://127.0.0.1:9/closed"})
    last = client.post("/api/webhook/test").get_json()["last"]
    assert last["ok"] is False and "Could not reach the address" in last["detail"]


def test_launch_is_refused_without_an_api_key(tmp_path):
    config = Config(api_key="", base_url="https://llm.test/api/v1", models=("a:free",), db_path=tmp_path / "h.db")
    client = create_app(config, llm=OpenRouter(config, get=unreachable)).test_client()
    response = client.post("/api/campaigns", json={"brief": BRIEF})
    assert response.status_code == 503 and "No API key is set" in response.get_json()["error"]


def test_launch_is_refused_when_too_few_free_requests_are_left(tmp_path):
    config = Config(api_key=uuid4().hex, base_url="https://llm.test/api/v1",
                    models=("a:free", "openrouter/free"), db_path=tmp_path / "h.db")

    def get(url, **kwargs):
        if url.endswith("/key"):
            return FakeResponse(body={"data": {"is_free_tier": True, "free_model_daily_requests":
                                               {"used": 47, "limit": 50, "remaining": 3}}})
        return FakeResponse(body={"data": []})

    client = create_app(config, llm=OpenRouter(config, get=get)).test_client()
    response = client.post("/api/campaigns", json={"brief": BRIEF})
    assert response.status_code == 429
    assert "needs at least 6 AI requests, and 3 of today's 50" in response.get_json()["error"]
    assert client.get("/api/campaigns").get_json()["campaigns"] == []


def test_work_in_flight_at_shutdown_is_closed_out_on_restart(config, llm):
    store = Store(config.db_path)
    campaign_id = store.create_campaign(BRIEF, ["content", "email"])
    store.update_deliverable(campaign_id, "content", status="drafted", content="# Done")
    store.update_deliverable(campaign_id, "email", status="writing", content="partial")

    client = create_app(config, llm=llm).test_client()
    data = client.get(f"/api/campaigns/{campaign_id}").get_json()
    assert data["status"] == "failed" and "restarted" in data["error"]
    assert {p["agent"]: p["status"] for p in data["deliverables"]} == {"content": "ready", "email": "failed"}
