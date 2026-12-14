"""Shared fixtures. Nothing in the test suite talks to a real AI service."""
import time
from uuid import uuid4

import pytest

from hive.config import Config
from hive.demo import DemoLLM
from hive.llm import Reply
from hive.store import Store

BRIEF = "We are launching Relay, a shared inbox for support teams of five to twenty people."
PROFILE = {
    "company": "Northwind Labs",
    "offer": "Relay, a shared inbox for support teams",
    "audience": "Support leads at small software companies",
    "voice": "Plain and direct",
    "proof": "",
    "avoid": "Never say 'revolutionary'",
    "website": "",
}


class ScriptedLLM(DemoLLM):
    """Demo replies by default; a label can be overridden with text, a callable or an exception."""

    def __init__(self, overrides=None):
        super().__init__(delay=0)
        self.overrides = dict(overrides or {})
        self.calls = []

    def chat(self, system, user, *, label="call", **kwargs):
        self.calls.append({"label": label, "system": system, "user": user})
        if label in self.overrides:
            result = self.overrides[label]
            if isinstance(result, Exception):
                raise result
            return Reply(result() if callable(result) else result, "scripted")
        return super().chat(system, user, label=label, **kwargs)

    def labels(self):
        return [call["label"] for call in self.calls]

    def prompt(self, label):
        return next(call["user"] for call in self.calls if call["label"] == label)


@pytest.fixture
def config(tmp_path):
    return Config(api_key=uuid4().hex, base_url="https://llm.test/api/v1",
                  models=("model-a", "model-b"), db_path=tmp_path / "hive.db")


@pytest.fixture
def store(config):
    return Store(config.db_path)


def wait_until(check, timeout=5.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        result = check()
        if result:
            return result
        time.sleep(0.02)
    raise AssertionError("timed out waiting for the condition")
