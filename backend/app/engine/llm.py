"""AI client for the hybrid engine: Claude (when ANTHROPIC_API_KEY is set) or
Google Gemini on its free tier (GEMINI_API_KEY). Every call must return strict
JSON validated by the caller; on any failure, or when a usage cap is reached,
the caller falls back to the deterministic offline engine, so the product never
breaks because the AI is unavailable.

Gemini is used sparingly: only to understand sentences the offline rules can't,
at most AGENTJERRY_AI_MINUTE_CAP requests a minute and AGENTJERRY_AI_DAILY_CAP a
day (counted in the database), with identical requests answered from a cache."""
from __future__ import annotations

import hashlib
import json
import logging
import re
import threading
import time
from collections import OrderedDict
from datetime import datetime, timezone
from typing import Any

import httpx

from .. import config

log = logging.getLogger("agentjerry.llm")


class LLMUnavailable(RuntimeError):
    pass


def provider() -> str:
    if config.ANTHROPIC_API_KEY:
        return "anthropic"
    if config.GEMINI_API_KEY:
        return "gemini"
    return "offline"


def enabled() -> bool:
    return provider() != "offline"


def full() -> bool:
    """Whether the AI also writes drafts and sorts replies. Only with Claude: on the
    Gemini free tier the AI is kept for understanding sentences the rules miss."""
    return provider() == "anthropic"


def usage_today() -> dict[str, int]:
    from ..db import SessionLocal
    from ..models import AiUsage
    with SessionLocal() as db:
        u = db.get(AiUsage, _today())
        return {"requests": u.requests if u else 0, "input_tokens": u.input_tokens if u else 0,
                "output_tokens": u.output_tokens if u else 0, "daily_cap": config.AI_DAILY_CAP,
                "minute_cap": config.AI_MINUTE_CAP}


def status() -> dict[str, Any]:
    p = provider()
    model = {"anthropic": config.ANTHROPIC_MODEL, "gemini": config.GEMINI_MODEL}.get(p)
    out: dict[str, Any] = {"provider": p, "model": model, "enabled": p != "offline"}
    if p == "gemini":
        try:
            out["usage"] = usage_today()
        except Exception:  # the usage table may not exist yet during start-up
            pass
    return out


# ---- free-tier guard: caps, cache, usage counting (Gemini) ----
_lock = threading.Lock()
_minute: list[float] = []
_cache: "OrderedDict[str, Any]" = OrderedDict()
CACHE_SIZE = 200


def _today() -> str:
    return datetime.now(timezone.utc).date().isoformat()


def _reserve() -> None:
    """Count one request against both caps, or refuse before any network call."""
    from ..db import session_scope
    from ..models import AiUsage
    with _lock:
        now = time.monotonic()
        _minute[:] = [t for t in _minute if now - t < 60]
        if len(_minute) >= config.AI_MINUTE_CAP:
            raise LLMUnavailable("AI minute cap reached; using the offline engine")
        with session_scope() as db:
            u = db.get(AiUsage, _today())
            if u is None:
                u = AiUsage(day=_today(), requests=0, input_tokens=0, output_tokens=0)
                db.add(u)
            if u.requests >= config.AI_DAILY_CAP:
                raise LLMUnavailable("AI daily cap reached; using the offline engine")
            u.requests += 1
        _minute.append(now)


def _record_tokens(inp: int, out: int) -> None:
    from ..db import session_scope
    from ..models import AiUsage
    with session_scope() as db:
        u = db.get(AiUsage, _today())
        if u:
            u.input_tokens += int(inp or 0)
            u.output_tokens += int(out or 0)


def _gemini(system: str, user: str, max_tokens: int) -> Any:
    key = hashlib.sha256("\n".join((config.GEMINI_MODEL, system, user)).encode()).hexdigest()
    with _lock:
        if key in _cache:
            _cache.move_to_end(key)
            return _cache[key]
    _reserve()
    resp = httpx.post(
        f"https://generativelanguage.googleapis.com/v1beta/models/{config.GEMINI_MODEL}:generateContent",
        headers={"x-goog-api-key": config.GEMINI_API_KEY, "content-type": "application/json"},  # key never in the URL
        json={"systemInstruction": {"parts": [{"text": system}]},
              "contents": [{"role": "user", "parts": [{"text": user}]}],
              "generationConfig": {"maxOutputTokens": max_tokens, "temperature": 0.1,
                                   "responseMimeType": "application/json"}},
        timeout=config.LLM_TIMEOUT_S,
    )
    resp.raise_for_status()
    data = resp.json()
    meta = data.get("usageMetadata") or {}
    _record_tokens(meta.get("promptTokenCount", 0), meta.get("candidatesTokenCount", 0))
    parts = ((data.get("candidates") or [{}])[0].get("content") or {}).get("parts") or []
    out = _extract_json("".join(p.get("text", "") for p in parts))
    with _lock:
        _cache[key] = out
        if len(_cache) > CACHE_SIZE:
            _cache.popitem(last=False)
    return out


def _extract_json(text: str) -> Any:
    text = text.strip()
    fence = re.search(r"```(?:json)?\s*(.+?)```", text, re.S)
    if fence:
        text = fence.group(1).strip()
    start = min([i for i in (text.find("{"), text.find("[")) if i >= 0], default=-1)
    if start < 0:
        raise ValueError("no JSON found")
    return json.loads(text[start:])


def call_json(system: str, user: str, max_tokens: int = 2000) -> Any:
    p = provider()
    if p == "offline":
        raise LLMUnavailable("No AI key configured")
    if p == "gemini":
        try:
            return _gemini(system, user, min(max_tokens, 600))  # short answers keep usage low
        except LLMUnavailable as exc:
            log.info("%s", exc)
            raise
        except Exception as exc:  # network, HTTP, JSON: all fall back
            log.warning("Gemini call failed, falling back to offline engine: %s", type(exc).__name__)
            raise LLMUnavailable(str(exc)[:200]) from exc
    try:
        resp = httpx.post(
            "https://api.anthropic.com/v1/messages",
            headers={"x-api-key": config.ANTHROPIC_API_KEY, "anthropic-version": "2023-06-01",
                     "content-type": "application/json"},
            json={"model": config.ANTHROPIC_MODEL, "max_tokens": max_tokens, "system": system,
                  "messages": [{"role": "user", "content": user}]},
            timeout=config.LLM_TIMEOUT_S,
        )
        resp.raise_for_status()
        data = resp.json()
        text = "".join(b.get("text", "") for b in data.get("content", []) if b.get("type") == "text")
        return _extract_json(text)
    except Exception as exc:  # network, HTTP, JSON — all fall back
        log.warning("LLM call failed, falling back to offline engine: %s", exc)
        raise LLMUnavailable(str(exc)) from exc


UNDERSTAND_SYSTEM = """You convert a business user's plain-language automation request into JSON.
Return ONLY a JSON object with these keys (use null when the user did not say):
{
 "purpose": one of "follow_up","payment_reminder","interview_invite","welcome","thank_you","custom","report","analysis" or null (analysis = just look at / analyse a spreadsheet, no email),
 "entity": {"singular": str, "plural": str} or null,       // who the agent targets, e.g. lead/leads
 "department": one of "sales","hr","finance","support","general",
 "trigger": {"type": "schedule"|"manual"|null, "frequency": "daily"|"weekdays"|"weekly"|"monthly"|null,
             "day_of_week": lowercase weekday or null, "day_of_month": int or null, "time": "HH:MM" 24h or null},
 "source_hint": the words naming the data source (e.g. "my sales spreadsheet") or null,
 "filter_word": the single adjective that selects rows (e.g. "new", "overdue", "shortlisted") or null,
 "approval_explicit": true if they want to review/approve first, false if they explicitly want auto-send, else null,
 "tone": "friendly"|"formal"|"concise" or null,
 "fixed_email": an email address mentioned for receiving a report, or null,
 "report_to_role": e.g. "manager" or null,
 "sender": a sign-off name if stated, or null,
 "instructions": any extra writing instructions in the user's words, or ""
}
Never invent facts that are not in the request."""


def understand(text: str) -> dict[str, Any]:
    out = call_json(UNDERSTAND_SYSTEM, text, max_tokens=800)
    if not isinstance(out, dict):
        raise LLMUnavailable("understanding did not return an object")
    allowed_p = {"follow_up", "payment_reminder", "interview_invite", "welcome", "thank_you", "custom", "report", "analysis", None}
    if out.get("purpose") not in allowed_p:
        out["purpose"] = None
    tr = out.get("trigger") or {}
    if tr.get("time") and not re.fullmatch(r"\d{2}:\d{2}", str(tr["time"])):
        tr["time"] = None
    out["trigger"] = tr
    return out


DRAFT_SYSTEM = """You write short, specific business emails for a company, one per recipient.
Rules: use only facts given in the recipient record and the knowledge passages; never invent prices,
dates or promises; no placeholders like [Name]; 70-140 words; sign off with the sender name and company.
Return ONLY JSON: [{"index": int, "subject": str, "body": str, "used_passage": int|null}]"""


def draft_batch(spec: dict[str, Any], items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    payload = {"purpose": spec.get("purpose"), "tone": spec.get("tone"), "sender": spec.get("sender"),
               "company": spec.get("company"), "extra_instructions": spec.get("instructions", ""),
               "must_mention": [m.get("line") or m.get("topic") for m in spec.get("mention_lines") or []],
               "recipients": items}
    out = call_json(DRAFT_SYSTEM, json.dumps(payload, ensure_ascii=False), max_tokens=min(8000, 400 * len(items) + 500))
    if not isinstance(out, list):
        raise LLMUnavailable("draft did not return a list")
    return out
