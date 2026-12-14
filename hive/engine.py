"""The campaign pipeline: plan, write in parallel, brand review, then one round of fixes."""
from __future__ import annotations

import json
import logging
from concurrent.futures import ThreadPoolExecutor

from . import agents as team
from .llm import LLMError
from .store import Store, now, provisional_title

log = logging.getLogger("hive.engine")

MAX_REVIEW_NOTES = 4


class Conflict(Exception):
    """The requested action does not fit the campaign's current state."""


def parse_json(text: str) -> dict:
    """Read the JSON object out of a model reply, tolerating fences and stray prose around it."""
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end <= start:
        raise ValueError("no JSON object in the reply")
    data = json.loads(text[start:end + 1], strict=False)
    if not isinstance(data, dict):
        raise ValueError("the reply is not a JSON object")
    return data


def clean_markdown(text: str) -> str:
    """Unwrap a reply that a model put inside one big code fence."""
    text = text.strip()
    if text.startswith("```") and text.endswith("```") and text.count("```") == 2:
        text = text[text.find("\n") + 1:text.rfind("```")] if "\n" in text else ""
    return text.strip()


def normalise_plan(data: dict, brief: str, agents: list[team.Agent]) -> dict:
    """Coerce the Chief of Staff's JSON into the exact shape the rest of the pipeline relies on."""

    def text(key: str) -> str:
        value = data.get(key)
        return value.strip() if isinstance(value, str) else ""

    def items(key: str, limit: int) -> list[str]:
        value = data.get(key)
        if isinstance(value, str):
            value = [value]
        if not isinstance(value, list):
            return []
        return [str(item).strip() for item in value if str(item).strip()][:limit]

    assignments = data.get("assignments") if isinstance(data.get("assignments"), dict) else {}
    return {
        "title": text("title")[:80] or provisional_title(brief),
        "product": text("product"),
        "summary": text("summary"),
        "audience": text("audience"),
        "positioning": text("positioning"),
        "core_message": text("core_message"),
        "key_messages": items("key_messages", 5),
        "call_to_action": text("call_to_action"),
        "tone": text("tone"),
        "assumptions": items("assumptions", 8),
        "assignments": {
            agent.key: (assignments.get(agent.key).strip()
                        if isinstance(assignments.get(agent.key), str) and assignments.get(agent.key).strip()
                        else f"Produce the {agent.deliverable.lower()} for this campaign.")
            for agent in agents
        },
    }


class Engine:
    def __init__(self, store: Store, llm, on_finish=None):
        self.store = store
        self.llm = llm
        self.on_finish = on_finish
        self._jobs = ThreadPoolExecutor(max_workers=4, thread_name_prefix="hive-job")

    # entry points -----------------------------------------------------------

    def start(self, campaign_id: str) -> None:
        self._jobs.submit(self.run, campaign_id)

    def run(self, campaign_id: str) -> None:
        try:
            self._pipeline(campaign_id)
        except LLMError as exc:
            self._fail(campaign_id, str(exc))
        except Exception:
            log.exception("Campaign %s crashed", campaign_id)
            self._fail(campaign_id, "Hive hit an unexpected error. The server log has the details.")
        if self.on_finish:
            try:
                self.on_finish(self.store.get_campaign(campaign_id))
            except Exception:
                log.exception("The finish hook failed for campaign %s", campaign_id)

    def request_changes(self, campaign_id: str, agent_key: str, feedback: str) -> dict:
        """Have one specialist redo its piece: revise it to the feedback, or rewrite it if it failed."""
        campaign = self.store.get_campaign(campaign_id)
        piece = next(d for d in campaign["deliverables"] if d["agent"] == agent_key)
        if campaign["status"] == "running":
            raise Conflict("The campaign is still running. Wait for it to finish.")
        if piece["status"] not in ("ready", "failed"):
            raise Conflict("This piece is already being worked on.")
        if not campaign["strategy"]:
            raise Conflict("This campaign stopped before a strategy was set. Run it again instead.")
        agent = team.SPECIALISTS[agent_key]
        if piece["content"]:
            if not feedback:
                raise Conflict("Say what should change.")
            self.store.update_deliverable(campaign_id, agent_key, status="revising", approved=0, error=None)
            accepted = self.store.get_campaign(campaign_id)
            self._jobs.submit(self._revise, campaign_id, agent, [feedback], "the client")
        else:
            self.store.update_deliverable(campaign_id, agent_key, status="writing", approved=0, error=None)
            profile = self.store.get_setting("profile", {})
            accepted = self.store.get_campaign(campaign_id)
            self._jobs.submit(self._write, campaign_id, agent, profile, campaign["brief"],
                              campaign["strategy"], "ready")

        return accepted

    # pipeline ---------------------------------------------------------------

    def _pipeline(self, campaign_id: str) -> None:
        campaign = self.store.get_campaign(campaign_id)
        profile = self.store.get_setting("profile", {})
        brief = campaign["brief"]
        agents = [team.SPECIALISTS[key] for key in campaign["channels"]]

        plan = self._plan(profile, brief, agents)
        self.store.update_campaign(campaign_id, title=plan["title"], strategy=plan, stage="writing")
        for agent in agents:
            self.store.update_deliverable(campaign_id, agent.key, assignment=plan["assignments"][agent.key])

        with ThreadPoolExecutor(max_workers=len(agents)) as pool:
            list(pool.map(lambda a: self._write(campaign_id, a, profile, brief, plan), agents))

        pieces = {d["agent"]: d for d in self.store.get_campaign(campaign_id)["deliverables"]}
        drafted = [a for a in agents if pieces[a.key]["status"] == "drafted"]
        if not drafted:
            raise LLMError(next((p["error"] for p in pieces.values() if p["error"]),
                                "None of the pieces could be written."))

        self.store.update_campaign(campaign_id, stage="reviewing")
        summary, verdicts = self._review(profile, brief, plan, [(a, pieces[a.key]["content"]) for a in drafted])
        self.store.update_campaign(campaign_id, review_summary=summary)
        flagged = [a for a in drafted if verdicts.get(a.key, {}).get("verdict") == "revise"]
        for agent in drafted:
            self.store.update_deliverable(
                campaign_id, agent.key, review=verdicts.get(agent.key),
                status="revising" if agent in flagged else "ready",
            )

        if flagged:
            self.store.update_campaign(campaign_id, stage="revising")
            with ThreadPoolExecutor(max_workers=len(flagged)) as pool:
                list(pool.map(
                    lambda a: self._revise(campaign_id, a, verdicts[a.key]["notes"], f"the {team.REVIEWER.name}"),
                    flagged,
                ))
        self.store.update_campaign(campaign_id, status="complete", stage="done", finished_at=now())

    def _plan(self, profile: dict, brief: str, agents: list[team.Agent]) -> dict:
        data = self._ask_json("plan", team.CHIEF_SYSTEM, team.plan_prompt(profile, brief, agents))
        plan = normalise_plan(data or {}, brief, agents)
        if data is None:
            plan["assumptions"].append(
                "The Chief of Staff's plan could not be read, so the team worked straight from the brief."
            )
        return plan

    def _review(self, profile: dict, brief: str, plan: dict,
                drafts: list[tuple[team.Agent, str]]) -> tuple[str, dict]:
        try:
            data = self._ask_json("review", team.REVIEWER_SYSTEM, team.review_prompt(profile, brief, plan, drafts))
        except LLMError as exc:
            return f"The brand review was skipped. {exc}", {}
        if data is None:
            return "The brand review was skipped because the reviewer's answer could not be read.", {}
        raw = data.get("deliverables") if isinstance(data.get("deliverables"), dict) else {}
        verdicts = {}
        for agent, _ in drafts:
            entry = raw.get(agent.key) if isinstance(raw.get(agent.key), dict) else {}
            notes = entry.get("notes") if isinstance(entry.get("notes"), list) else []
            notes = [str(note).strip() for note in notes if str(note).strip()][:MAX_REVIEW_NOTES]
            revise = str(entry.get("verdict") or "").strip().lower() == "revise" and bool(notes)
            verdicts[agent.key] = {"verdict": "revise" if revise else "approve", "notes": notes if revise else []}
        summary = data.get("summary")
        return (summary.strip() if isinstance(summary, str) else ""), verdicts

    def _ask_json(self, label: str, system: str, user: str) -> dict | None:
        for attempt in (1, 2):
            reply = self.llm.chat(system, user, label=label, json_mode=True, temperature=0.3, max_tokens=4000)
            try:
                return parse_json(reply.text)
            except ValueError as exc:
                log.warning("[%s] unreadable JSON from %s on attempt %d: %s", label, reply.model, attempt, exc)
        return None

    # single pieces ----------------------------------------------------------

    def _write(self, campaign_id: str, agent: team.Agent, profile: dict, brief: str, plan: dict,
               done_status: str = "drafted") -> None:
        def update(**fields):
            self.store.update_deliverable(campaign_id, agent.key, **fields)

        update(status="writing", content="", error=None, review=None)
        try:
            reply = self.llm.chat(
                team.specialist_system(agent), team.write_prompt(profile, brief, plan, agent),
                label=agent.key, on_text=lambda text: update(content=text),
            )
            update(content=clean_markdown(reply.text), status=done_status, model=reply.model)
        except LLMError as exc:
            update(status="failed", content="", error=str(exc))
        except Exception:
            log.exception("Writing %s failed for campaign %s", agent.key, campaign_id)
            update(status="failed", content="", error="Hive hit an unexpected error while writing this piece.")

    def _revise(self, campaign_id: str, agent: team.Agent, notes: list[str], requested_by: str) -> None:
        def update(**fields):
            self.store.update_deliverable(campaign_id, agent.key, **fields)

        try:
            campaign = self.store.get_campaign(campaign_id)
            piece = next(d for d in campaign["deliverables"] if d["agent"] == agent.key)
            profile = self.store.get_setting("profile", {})
            reply = self.llm.chat(
                team.specialist_system(agent),
                team.revise_prompt(profile, campaign["brief"], campaign["strategy"], agent,
                                   piece["content"], notes, requested_by),
                label=f"{agent.key}:revise",
            )
            update(content=clean_markdown(reply.text), status="ready", model=reply.model,
                   revisions=piece["revisions"] + 1, error=None)
        except LLMError as exc:
            update(status="ready", error=f"The requested changes could not be made. {exc}")
        except Exception:
            log.exception("Revising %s failed for campaign %s", agent.key, campaign_id)
            update(status="ready", error="The requested changes could not be made because of an unexpected error.")

    def _fail(self, campaign_id: str, message: str) -> None:
        campaign = self.store.get_campaign(campaign_id)
        if campaign is None:
            return
        for piece in campaign["deliverables"]:
            if piece["status"] in ("queued", "writing"):
                self.store.update_deliverable(campaign_id, piece["agent"], status="failed", content="")
            elif piece["status"] in ("drafted", "revising"):
                self.store.update_deliverable(campaign_id, piece["agent"], status="ready")
        self.store.update_campaign(campaign_id, status="failed", stage="done", error=message, finished_at=now())
