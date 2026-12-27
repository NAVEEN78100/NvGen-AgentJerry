"""Gemini on the free tier, against a fake Gemini (no real requests): used only for
sentences the offline rules can't understand, answers cached, hard per-minute and
per-day caps, and the offline engine takes over on any failure."""
import json

import pytest

UNCLEAR = "Help my team stay in touch with the people we met at last month's expo, every other Tuesday"
CLEAR = "Every Monday follow up with new leads"


class FakeGemini:
    def __init__(self, status=200):
        self.calls, self.status = [], status

    def __call__(self, url, headers=None, json=None, timeout=None):  # stands in for httpx.post
        import httpx
        self.calls.append({"url": url, "headers": headers, "body": json})
        answer = {"purpose": "follow_up", "entity": {"singular": "person", "plural": "people"},
                  "department": "sales", "trigger": {"type": "schedule", "frequency": "weekly", "day_of_week": "tuesday"}}
        payload = {"candidates": [{"content": {"parts": [{"text": __import__("json").dumps(answer)}]}}],
                   "usageMetadata": {"promptTokenCount": 300, "candidatesTokenCount": 60}}
        return httpx.Response(self.status, json=payload, request=httpx.Request("POST", url))


@pytest.fixture()
def gemini(monkeypatch):
    from app import config
    from app.db import session_scope
    from app.engine import llm
    from app.models import AiUsage
    monkeypatch.setattr(config, "GEMINI_API_KEY", "test-key")
    monkeypatch.setattr(config, "ANTHROPIC_API_KEY", "")
    fake = FakeGemini()
    monkeypatch.setattr(llm.httpx, "post", fake)
    llm._cache.clear()
    llm._minute.clear()
    with session_scope() as db:
        db.query(AiUsage).delete()
    yield fake
    llm._cache.clear()
    llm._minute.clear()


def test_gemini_only_reads_sentences_the_rules_cannot(client, auth, gemini):
    from app.engine import llm
    assert llm.provider() == "gemini" and llm.full() is False
    clear = client.post("/api/studio", headers=auth, json={"prompt": CLEAR}).json()
    assert gemini.calls == [] and clear["engine"] == "offline"
    unclear = client.post("/api/studio", headers=auth, json={"prompt": UNCLEAR}).json()
    assert len(gemini.calls) == 1 and unclear["engine"] == "gemini"
    assert unclear["requirement"]["purpose"] == "follow_up"
    call = gemini.calls[0]
    assert call["headers"]["x-goog-api-key"] == "test-key" and "key=" not in call["url"]  # key never in the URL
    assert call["body"]["generationConfig"]["maxOutputTokens"] <= 600
    usage = client.get("/api/settings", headers=auth).json()["engine"]["usage"]
    assert usage["requests"] == 1 and usage["input_tokens"] == 300 and usage["daily_cap"] == 100


def test_same_sentence_is_answered_from_the_cache(client, auth, gemini):
    for _ in range(3):
        client.post("/api/studio", headers=auth, json={"prompt": UNCLEAR})
    assert len(gemini.calls) == 1


def test_daily_and_minute_caps_fall_back_to_offline(client, auth, gemini, monkeypatch):
    from app import config
    from app.engine import llm
    monkeypatch.setattr(config, "AI_MINUTE_CAP", 2)
    for i in range(4):
        llm._cache.clear()
        r = client.post("/api/studio", headers=auth, json={"prompt": UNCLEAR + f" #{i}"})
        assert r.status_code == 200  # never breaks: the offline engine answers
    assert len(gemini.calls) == 2  # minute cap
    llm._minute.clear()
    monkeypatch.setattr(config, "AI_MINUTE_CAP", 100)
    monkeypatch.setattr(config, "AI_DAILY_CAP", 3)
    for i in range(4):
        client.post("/api/studio", headers=auth, json={"prompt": UNCLEAR + f" day #{i}"})
    assert len(gemini.calls) == 3  # 2 earlier + 1 more, then the daily cap holds
    assert llm.usage_today()["requests"] == 3


def test_failures_fall_back_and_drafts_and_replies_stay_offline(client, auth, gemini):
    from app.runtime.replies import classify
    gemini.status = 500
    r = client.post("/api/studio", headers=auth, json={"prompt": UNCLEAR + " (failure case)"})
    assert r.status_code == 200 and r.json()["engine"] == "offline"
    n = len(gemini.calls)
    assert classify("Sounds great, I'm interested!")[0] == "interested"
    assert len(gemini.calls) == n  # sorting replies doesn't spend the free tier


def test_tests_never_see_the_real_key():
    import os
    assert os.environ.get("GEMINI_API_KEY") == "" and os.environ.get("AGENTJERRY_IGNORE_DOTENV") == "1"
