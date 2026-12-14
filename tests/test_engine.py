import pytest

from hive import agents as team
from hive.engine import Conflict, Engine, clean_markdown, normalise_plan, parse_json
from hive.llm import AuthError, LLMError

from .conftest import BRIEF, PROFILE, ScriptedLLM

ALL = list(team.SPECIALISTS)


def run(store, llm, channels=ALL, finished=None):
    store.set_setting("profile", PROFILE)
    engine = Engine(store, llm, on_finish=finished)
    campaign_id = store.create_campaign(BRIEF, channels)
    engine.run(campaign_id)
    return engine, store.get_campaign(campaign_id)


def pieces(campaign):
    return {piece["agent"]: piece for piece in campaign["deliverables"]}


def test_full_run_revises_only_the_piece_the_reviewer_flagged(store):
    llm = ScriptedLLM()
    _, campaign = run(store, llm)

    assert (campaign["status"], campaign["stage"]) == ("complete", "done")
    assert campaign["title"].startswith("Demo:")
    assert campaign["finished_at"]
    assert sorted(llm.labels()) == sorted(["plan", *ALL, "review", "social:revise"])
    for key, piece in pieces(campaign).items():
        assert piece["status"] == "ready" and piece["content"]
        assert piece["revisions"] == (1 if key == "social" else 0)
        assert piece["review"]["verdict"] == ("revise" if key == "social" else "approve")
    assert "revised after feedback" in pieces(campaign)["social"]["content"]


def test_every_specialist_gets_the_brief_the_profile_and_the_shared_strategy(store):
    """Regression: specialists once saw only a one-line assignment and wrote about different products."""
    llm = ScriptedLLM()
    run(store, llm)
    for key in ALL:
        prompt = llm.prompt(key)
        assert BRIEF in prompt
        assert "Company name: Northwind Labs" in prompt
        assert "Never say: Never say 'revolutionary'" in prompt
        assert "Product name: Sample Product" in prompt
        assert "Primary call to action: See how it works" in prompt
        assert team.SPECIALISTS[key].format in prompt


def test_reviewer_sees_every_draft_and_the_revision_carries_its_notes(store):
    llm = ScriptedLLM()
    run(store, llm)
    review = llm.prompt("review")
    assert all(f'<draft key="{key}"' in review for key in ALL)
    revision = llm.prompt("social:revise")
    assert "End every LinkedIn post with the campaign's call to action." in revision
    assert "Changes requested by the Brand Voice Guardian" in revision


def test_only_the_chosen_channels_run(store):
    llm = ScriptedLLM()
    _, campaign = run(store, llm, channels=["email", "seo"])
    assert [p["agent"] for p in campaign["deliverables"]] == ["email", "seo"]
    assert sorted(llm.labels()) == ["email", "plan", "review", "seo"]


def test_one_failed_piece_does_not_sink_the_campaign(store):
    llm = ScriptedLLM({"email": LLMError("model-a is rate-limited right now")})
    _, campaign = run(store, llm)
    assert campaign["status"] == "complete"
    email = pieces(campaign)["email"]
    assert (email["status"], email["content"]) == ("failed", "")
    assert "rate-limited" in email["error"]
    assert all(p["status"] == "ready" for key, p in pieces(campaign).items() if key != "email")
    assert '<draft key="email"' not in llm.prompt("review")


def test_campaign_fails_with_the_real_reason_when_nothing_can_be_written(store):
    finished = []
    llm = ScriptedLLM({key: LLMError("Today's free AI requests are used up.") for key in ALL})
    _, campaign = run(store, llm, finished=finished.append)
    assert campaign["status"] == "failed"
    assert campaign["error"] == "Today's free AI requests are used up."
    assert all(p["status"] == "failed" for p in campaign["deliverables"])
    assert "review" not in llm.labels()
    assert [c["id"] for c in finished] == [campaign["id"]]


def test_campaign_fails_when_the_plan_cannot_be_requested(store):
    llm = ScriptedLLM({"plan": AuthError("OpenRouter rejected the API key.")})
    _, campaign = run(store, llm)
    assert (campaign["status"], campaign["error"]) == ("failed", "OpenRouter rejected the API key.")
    assert llm.labels() == ["plan"]


def test_unreadable_plan_is_retried_then_the_team_works_from_the_brief(store):
    llm = ScriptedLLM({"plan": "Sure! Here is the plan you asked for."})
    _, campaign = run(store, llm)
    assert llm.labels().count("plan") == 2
    assert campaign["status"] == "complete"
    assert any("could not be read" in a for a in campaign["strategy"]["assumptions"])
    assert BRIEF in llm.prompt("content")


def test_campaign_still_completes_when_the_review_is_unavailable(store):
    llm = ScriptedLLM({"review": LLMError("None of the configured AI models could answer.")})
    _, campaign = run(store, llm)
    assert campaign["status"] == "complete"
    assert campaign["review_summary"].startswith("The brand review was skipped.")
    assert all(p["status"] == "ready" and p["review"] is None for p in campaign["deliverables"])


def test_a_verdict_without_notes_counts_as_approval(store):
    review = '{"summary": "Fine.", "deliverables": {"content": {"verdict": "revise", "notes": []}}}'
    llm = ScriptedLLM({"review": review})
    _, campaign = run(store, llm, channels=["content"])
    assert pieces(campaign)["content"]["review"] == {"verdict": "approve", "notes": []}
    assert "content:revise" not in llm.labels()


def test_client_feedback_revises_one_piece_and_clears_its_approval(store):
    llm = ScriptedLLM()
    engine, campaign = run(store, llm)
    store.update_deliverable(campaign["id"], "email", approved=1)

    engine.request_changes(campaign["id"], "email", "Make every email shorter.")
    engine._jobs.shutdown(wait=True)

    email = pieces(store.get_campaign(campaign["id"]))["email"]
    assert (email["status"], email["revisions"], email["approved"]) == ("ready", 1, False)
    revision = llm.prompt("email:revise")
    assert "Make every email shorter." in revision and "Changes requested by the client" in revision


def test_a_failed_piece_can_be_written_again(store):
    llm = ScriptedLLM({"seo": LLMError("stopped responding mid-reply")})
    engine, campaign = run(store, llm)
    del llm.overrides["seo"]

    engine.request_changes(campaign["id"], "seo", "")
    engine._jobs.shutdown(wait=True)

    seo = pieces(store.get_campaign(campaign["id"]))["seo"]
    assert seo["status"] == "ready" and seo["content"].startswith("# SEO brief") and seo["error"] is None


def test_a_failed_revision_keeps_the_previous_draft(store):
    llm = ScriptedLLM()
    engine, campaign = run(store, llm)
    before = pieces(campaign)["content"]["content"]
    llm.overrides["content:revise"] = LLMError("model-a is rate-limited right now")

    engine.request_changes(campaign["id"], "content", "Add a fourth pillar.")
    engine._jobs.shutdown(wait=True)

    content = pieces(store.get_campaign(campaign["id"]))["content"]
    assert (content["status"], content["content"], content["revisions"]) == ("ready", before, 0)
    assert content["error"].startswith("The requested changes could not be made.")


def test_changes_cannot_be_requested_in_the_wrong_state(store):
    engine = Engine(store, ScriptedLLM())
    campaign_id = store.create_campaign(BRIEF, ["content"])
    with pytest.raises(Conflict, match="still running"):
        engine.request_changes(campaign_id, "content", "Shorter.")

    engine.run(campaign_id)
    with pytest.raises(Conflict, match="Say what should change"):
        engine.request_changes(campaign_id, "content", "")


@pytest.mark.parametrize("reply", [
    '{"a": 1}',
    '```json\n{"a": 1}\n```',
    'Here you go:\n{"a": 1}\nHope that helps!',
])
def test_parse_json_finds_the_object(reply):
    assert parse_json(reply) == {"a": 1}


def test_parse_json_accepts_raw_newlines_inside_strings():
    assert parse_json('{"a": "line one\nline two"}') == {"a": "line one\nline two"}


@pytest.mark.parametrize("reply", ["no json here", "[1, 2]", '{"a": '])
def test_parse_json_rejects_what_it_cannot_read(reply):
    with pytest.raises(ValueError):
        parse_json(reply)


def test_clean_markdown_unwraps_a_fenced_document_only():
    assert clean_markdown("```markdown\n# Title\n\nBody\n```") == "# Title\n\nBody"
    inner = "# Title\n\n```\ncode\n```\n\nMore"
    assert clean_markdown(inner) == inner


def test_normalise_plan_fills_every_gap():
    agents = [team.SPECIALISTS["content"], team.SPECIALISTS["seo"]]
    plan = normalise_plan({"key_messages": "just one", "assignments": {"content": "Lead with the problem."}},
                          BRIEF, agents)
    assert plan["title"] == "We are launching Relay, a shared inbox…"
    assert plan["key_messages"] == ["just one"]
    assert plan["assumptions"] == [] and plan["product"] == ""
    assert plan["assignments"] == {"content": "Lead with the problem.",
                                   "seo": "Produce the seo brief for this campaign."}
