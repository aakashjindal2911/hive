"""OpenRouter chat client: streams replies, falls back across models, fails in plain language."""
from __future__ import annotations

import json
import logging
import threading
import time
from contextlib import closing
from dataclasses import dataclass
from typing import Callable

import requests

from .config import Config

log = logging.getLogger("hive.llm")

CONNECT_TIMEOUT = 10      # seconds to open a connection
STALL_TIMEOUT = 30        # seconds of silence mid-reply before giving up on a model
FIRST_TOKEN_TIMEOUT = 45  # seconds a model may take to start answering
CALL_TIMEOUT = 240        # hard cap for one reply
COOLDOWN = 90             # seconds a failed model is skipped
MAX_PARALLEL = 4          # concurrent requests, kept well under the free tier's per-minute limit
STATUS_TTL = 20           # seconds the account status is cached
MODEL_LIST_TTL = 600      # seconds the list of existing models is cached

# Most free models are "reasoning" models. Thinking makes them slow and can use up the whole
# output budget before a single word of the answer, so ask for none first and step up only
# for models that insist on it. None means "do not send the field at all".
REASONING_LADDER = ("none", "low", None)


class LLMError(Exception):
    """A request could not be completed on any configured model."""


class AuthError(LLMError):
    """The API key is missing or was rejected."""


class QuotaError(LLMError):
    """The account's daily allowance of free requests is used up."""


class _ModelFailed(Exception):
    """This model could not answer; the next one should be tried."""

    def __init__(self, reason: str, cooldown: int = COOLDOWN, retry_after: float = 0):
        super().__init__(reason)
        self.cooldown = cooldown
        self.retry_after = retry_after


class _ReasoningRejected(Exception):
    """The model refused the reasoning setting it was sent."""


@dataclass(frozen=True)
class Reply:
    text: str
    model: str


@dataclass(frozen=True)
class _Request:
    system: str
    user: str
    json_mode: bool
    max_tokens: int
    temperature: float
    on_text: Callable[[str], None] | None


def _describe(error) -> str:
    if not isinstance(error, dict):
        return str(error)[:300]
    message = str(error.get("message") or "")
    raw = (error.get("metadata") or {}).get("raw")
    if raw and str(raw) not in message:
        message = f"{message}: {raw}"
    return message[:300]


def _seconds_until(reset_ms) -> float:
    try:
        return max(1.0, min(60.0, float(reset_ms) / 1000 - time.time() + 1))
    except (TypeError, ValueError):
        return 20.0


class OpenRouter:
    def __init__(self, config: Config, post=requests.post, get=requests.get, sleep=time.sleep):
        self.config = config
        self._post, self._get, self._sleep = post, get, sleep
        self._slots = threading.BoundedSemaphore(MAX_PARALLEL)
        self._lock = threading.Lock()
        self._cooling: dict[str, float] = {}
        self._effort: dict[str, int] = {}
        self._status: tuple[float, dict | None] = (0.0, None)
        self._model_ids: tuple[float, set | None] = (0.0, None)

    # chat -------------------------------------------------------------------

    def chat(self, system: str, user: str, *, label: str = "call", json_mode: bool = False,
             max_tokens: int = 6000, temperature: float = 0.7,
             on_text: Callable[[str], None] | None = None) -> Reply:
        """Return one reply, trying each configured model in order until one answers."""
        if not self.config.api_key:
            raise AuthError("No API key is set. Add OPENROUTER_API_KEY to the .env file and restart Hive.")
        request = _Request(system, user, json_mode, max_tokens, temperature, on_text)
        failures = []
        for model in self._candidates():
            try:
                with self._slots:
                    return self._ask(model, request)
            except _ModelFailed as exc:
                log.warning("[%s] %s failed: %s", label, model, exc)
                failures.append(f"{model} {exc}")
                self._cool(model, exc.cooldown)
        raise LLMError("None of the configured AI models could answer (" + "; ".join(failures) + ").")

    def _candidates(self) -> list[str]:
        """Configured models in order, minus any that are resting or that OpenRouter has dropped."""
        offered = self._existing_models()
        models = [m for m in self.config.models if offered is None or m in offered] or list(self.config.models)
        now = time.monotonic()
        with self._lock:
            ready = [m for m in models if self._cooling.get(m, 0) <= now]
        return ready or models

    def _cool(self, model: str, seconds: int) -> None:
        if seconds:
            with self._lock:
                self._cooling[model] = time.monotonic() + seconds

    def _ask(self, model: str, request: _Request) -> Reply:
        waited = False
        while True:
            step = self._effort.get(model, 0)
            try:
                return self._stream(model, REASONING_LADDER[step], request)
            except _ReasoningRejected:
                if step + 1 == len(REASONING_LADDER):
                    raise _ModelFailed("rejected every reasoning setting") from None
                self._effort[model] = step + 1
            except _ModelFailed as exc:
                if not exc.retry_after or waited:
                    raise
                waited = True
                self._sleep(exc.retry_after)

    def _stream(self, model: str, effort: str | None, request: _Request) -> Reply:
        payload = {
            "model": model,
            "stream": True,
            "max_tokens": request.max_tokens,
            "temperature": request.temperature,
            "messages": [
                {"role": "system", "content": request.system},
                {"role": "user", "content": request.user},
            ],
        }
        if request.json_mode:
            payload["response_format"] = {"type": "json_object"}
        if effort is not None:
            payload["reasoning"] = {"effort": effort}

        started = time.monotonic()
        try:
            response = self._post(
                f"{self.config.base_url}/chat/completions",
                headers={"Authorization": f"Bearer {self.config.api_key}"},
                json=payload, stream=True, timeout=(CONNECT_TIMEOUT, STALL_TIMEOUT),
            )
        except requests.RequestException as exc:
            raise _ModelFailed(f"could not be reached ({type(exc).__name__})", cooldown=0) from exc

        with closing(response):
            if response.status_code != 200:
                self._raise_for_status(response, effort)
            response.encoding = "utf-8"
            parts: list[str] = []
            served, finish, answering, last_emit = model, None, False, 0.0
            try:
                for line in response.iter_lines(decode_unicode=True):
                    elapsed = time.monotonic() - started
                    if elapsed > CALL_TIMEOUT:
                        raise _ModelFailed("took too long to finish")
                    if not answering and elapsed > FIRST_TOKEN_TIMEOUT:
                        raise _ModelFailed("did not start answering in time")
                    if not line or not line.startswith("data:"):
                        continue  # keep-alive comments and blank separators
                    data = line[5:].strip()
                    if data == "[DONE]":
                        break
                    try:
                        chunk = json.loads(data)
                    except ValueError:
                        continue
                    if chunk.get("error"):
                        raise _ModelFailed(_describe(chunk["error"]))
                    served = chunk.get("model") or served
                    for choice in chunk.get("choices") or []:
                        delta = choice.get("delta") or {}
                        if delta.get("content") or delta.get("reasoning"):
                            answering = True
                        if delta.get("content"):
                            parts.append(delta["content"])
                            if request.on_text and time.monotonic() - last_emit > 0.4:
                                last_emit = time.monotonic()
                                request.on_text("".join(parts))
                        finish = choice.get("finish_reason") or finish
            except requests.RequestException as exc:
                raise _ModelFailed("stopped responding mid-reply") from exc

        text = "".join(parts).strip()
        if not text:
            detail = " (it spent its whole budget on reasoning)" if finish == "length" else ""
            raise _ModelFailed("returned an empty answer" + detail)
        if finish == "length":
            log.warning("%s hit the length limit; its reply may be cut off", model)
        return Reply(text=text, model=served)

    def _raise_for_status(self, response, effort: str | None) -> None:
        try:
            error = response.json().get("error")
        except ValueError:
            error = None
        message = _describe(error) if error else response.text[:300]
        low = message.lower()
        status = response.status_code
        if status == 401:
            raise AuthError("OpenRouter rejected the API key. Check OPENROUTER_API_KEY in the .env file.")
        if status == 400 and "reasoning" in low and effort is not None:
            raise _ReasoningRejected()
        if status == 402:
            raise _ModelFailed("needs paid credits on the OpenRouter account")
        if status == 429 and "per-day" in low:
            raise QuotaError(
                "Today's free AI requests are used up. OpenRouter's free tier allows a fixed number "
                "per day and resets daily; adding credits to the OpenRouter account raises the limit."
            )
        if status == 429 and "per-min" in low:
            reset = ((error or {}).get("metadata") or {}).get("headers", {}).get("X-RateLimit-Reset")
            raise _ModelFailed("hit the per-minute limit", cooldown=0, retry_after=_seconds_until(reset))
        if status == 429:
            raise _ModelFailed("is rate-limited right now")
        # A 400 means this model disliked this request's shape, not that it is unhealthy: do not rest it.
        raise _ModelFailed(f"returned HTTP {status}: {message}", cooldown=0 if status == 400 else COOLDOWN)

    # account status ---------------------------------------------------------

    def status(self) -> dict:
        """Key validity, today's free-request allowance, and whether each model still exists."""
        with self._lock:
            at, cached = self._status
            if cached is not None and time.monotonic() - at < STATUS_TTL:
                return cached
        info = {
            "key": "missing", "free_tier": None, "daily": None,
            "models": [{"id": m, "available": None} for m in self.config.models],
        }
        if self.config.api_key:
            info["key"] = "unknown"
            try:
                response = self._get(
                    f"{self.config.base_url}/key", timeout=CONNECT_TIMEOUT,
                    headers={"Authorization": f"Bearer {self.config.api_key}"},
                )
                if response.status_code == 401:
                    info["key"] = "invalid"
                elif response.status_code == 200:
                    data = response.json().get("data") or {}
                    info["key"] = "ok"
                    info["free_tier"] = data.get("is_free_tier")
                    daily = data.get("free_model_daily_requests")
                    if isinstance(daily, dict):
                        info["daily"] = {k: daily.get(k) for k in ("used", "limit", "remaining")}
            except (requests.RequestException, ValueError, AttributeError):
                log.warning("Could not read the account status from %s", self.config.base_url)
        ids = self._existing_models()
        if ids is not None:
            for model in info["models"]:
                model["available"] = model["id"] in ids
        with self._lock:
            self._status = (time.monotonic(), info)
        return info

    def forget_status(self) -> None:
        with self._lock:
            self._status = (0.0, None)

    def _existing_models(self) -> set | None:
        at, ids = self._model_ids
        if ids is not None and time.monotonic() - at < MODEL_LIST_TTL:
            return ids
        try:
            response = self._get(f"{self.config.base_url}/models", timeout=CONNECT_TIMEOUT)
            if response.status_code != 200:
                return None
            ids = {m.get("id") for m in response.json().get("data") or []}
        except (requests.RequestException, ValueError, AttributeError):
            return None
        self._model_ids = (time.monotonic(), ids)
        return ids
