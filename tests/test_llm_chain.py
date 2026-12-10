"""Unit tests for the LLM chain added to cognitive_core:
- provider backoff ladder
- OpenRouter daily-budget governor (gate pacing, exhaustion, UTC rollover)
- NVIDIA key-pool rotation and empty-content retry
No network: urllib is monkeypatched everywhere.
"""

import json
import time
import urllib.request

import pytest

import cognitive_core as cc


class FakeResponse:
    """Minimal context-manager response returning a canned chat-completion body."""

    def __init__(self, body, status=200):
        self._body = json.dumps(body).encode("utf-8")
        self.status = status

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read(self):
        return self._body


def _chat_body(content, model="test/model"):
    return {"choices": [{"message": {"role": "assistant", "content": content}}], "model": model}


@pytest.fixture(autouse=True)
def _isolate_state(monkeypatch):
    """Save/restore mutable module state so tests never leak into each other."""
    saved = {
        "PROVIDER_FAILURES": dict(cc.PROVIDER_FAILURES),
        "PROVIDER_COOLDOWNS": dict(cc.PROVIDER_COOLDOWNS),
        "MODEL_FAILURES": dict(cc.MODEL_FAILURES),
        "MODEL_COOLDOWNS": dict(cc.MODEL_COOLDOWNS),
        "_OR_KEY_USED": dict(cc._OR_KEY_USED),
        "_OR_LAST_SUCCESS": cc._OR_LAST_SUCCESS,
        "NV_KEY_ROTATION_INDEX": cc.NV_KEY_ROTATION_INDEX,
    }
    yield
    cc.PROVIDER_FAILURES.clear(); cc.PROVIDER_FAILURES.update(saved["PROVIDER_FAILURES"])
    cc.PROVIDER_COOLDOWNS.clear(); cc.PROVIDER_COOLDOWNS.update(saved["PROVIDER_COOLDOWNS"])
    cc.MODEL_FAILURES.clear(); cc.MODEL_FAILURES.update(saved["MODEL_FAILURES"])
    cc.MODEL_COOLDOWNS.clear(); cc.MODEL_COOLDOWNS.update(saved["MODEL_COOLDOWNS"])
    cc._OR_KEY_USED.clear(); cc._OR_KEY_USED.update(saved["_OR_KEY_USED"])
    cc._OR_LAST_SUCCESS = saved["_OR_LAST_SUCCESS"]
    cc.NV_KEY_ROTATION_INDEX = saved["NV_KEY_ROTATION_INDEX"]


# ---------------------------------------------------------------- backoff ladder

def test_backoff_first_stage_is_30s():
    cc._note_provider_outcome("krutrim", False)
    cc._note_provider_outcome("krutrim", False)  # fails == 2 -> first stage
    remaining = cc.PROVIDER_COOLDOWNS["krutrim"] - time.time()
    assert 25.0 <= remaining <= 30.0


def test_backoff_escalates_then_caps():
    for _ in range(16):
        cc._note_provider_outcome("sarvam", False)
    remaining = cc.PROVIDER_COOLDOWNS["sarvam"] - time.time()
    assert 1700.0 <= remaining <= 1800.0


def test_backoff_success_resets():
    for _ in range(3):
        cc._note_provider_outcome("lumino", False)
    cc._note_provider_outcome("lumino", True)
    assert cc.PROVIDER_FAILURES["lumino"] == 0
    assert "lumino" not in cc.PROVIDER_COOLDOWNS


# ---------------------------------------------------------------- OpenRouter governor

def test_gate_open_on_fresh_day(monkeypatch):
    monkeypatch.setattr(cc, "OPENROUTER_KEYS", ["test-key-aaaaaaaaaa", "test-key-bbbbbbbbbb"])
    cc._OR_KEY_USED.clear()
    cc._OR_LAST_SUCCESS = 0.0
    assert cc._openrouter_gate() == pytest.approx(cc.OPENROUTER_TIMEOUT_SEC)


def test_gate_blocks_within_pacing_interval(monkeypatch):
    monkeypatch.setattr(cc, "OPENROUTER_KEYS", ["test-key-aaaaaaaaaa"])
    cc._OR_KEY_USED.clear()
    cc._OR_LAST_SUCCESS = time.time()
    assert cc._openrouter_gate() == 0.0


def test_gate_closed_when_all_keys_exhausted(monkeypatch):
    keys = ["test-key-aaaaaaaaaa", "test-key-bbbbbbbbbb"]
    monkeypatch.setattr(cc, "OPENROUTER_KEYS", keys)
    for k in keys:
        cc._openrouter_note_key_exhausted(k)
    assert cc._openrouter_gate() == 0.0


def test_gate_reopens_after_utc_date_rollover(monkeypatch):
    monkeypatch.setattr(cc, "OPENROUTER_KEYS", ["test-key-aaaaaaaaaa"])
    cc._openrouter_note_key_exhausted("test-key-aaaaaaaaaa")
    yesterday = time.strftime("%Y-%m-%d", time.gmtime(time.time() - 86400))
    key_slot = "test-key-aaaaaaaaaa"[:12]
    cc._OR_KEY_USED[key_slot] = (yesterday, cc.OPENROUTER_DAILY_CAP_PER_KEY)
    assert cc._openrouter_gate() > 0.0


def test_gate_blocked_call_makes_no_http(monkeypatch):
    monkeypatch.setattr(cc, "OPENROUTER_KEYS", ["test-key-aaaaaaaaaa"])
    cc._OR_KEY_USED.clear()
    cc._OR_LAST_SUCCESS = time.time()  # pacing window active

    def _boom(*a, **kw):
        raise AssertionError("HTTP attempted while governor gate was closed")

    monkeypatch.setattr(cc.urllib.request, "urlopen", _boom)
    assert cc.query_openrouter_single("test-key-aaaaaaaaaa", [{"role": "user", "content": "hi"}]) is None


# ---------------------------------------------------------------- NVIDIA key pool

def test_nvidia_rotates_through_pool(monkeypatch):
    keys = ["nv-test-1", "nv-test-2", "nv-test-3"]
    monkeypatch.setattr(cc, "NVIDIA_KEYS", keys)
    monkeypatch.setattr(cc, "NV_KEY_ROTATION_INDEX", 0)
    seen = []

    def _fake_urlopen(req, timeout=None):
        seen.append(req.get_header("Authorization"))
        return FakeResponse(_chat_body("Watching traffic from Indiranagar metro pillar."))

    monkeypatch.setattr(cc.urllib.request, "urlopen", _fake_urlopen)
    for _ in range(3):
        out = cc.query_nvidia_single([{"role": "user", "content": "act"}], max_tokens=30)
        assert out and len(out) > 3
    assert seen == [f"Bearer {k}" for k in keys]  # strict round-robin order


def test_nvidia_retries_next_key_on_empty_content(monkeypatch):
    keys = ["nv-empty-key", "nv-good-key"]
    monkeypatch.setattr(cc, "NVIDIA_KEYS", keys)
    monkeypatch.setattr(cc, "NV_KEY_ROTATION_INDEX", 0)
    calls = []

    def _fake_urlopen(req, timeout=None):
        calls.append(req.get_header("Authorization"))
        if len(calls) == 1:
            return FakeResponse(_chat_body(""))  # reasoning-only style empty content
        return FakeResponse(_chat_body("Grabbing filter coffee at a darshini."))

    monkeypatch.setattr(cc.urllib.request, "urlopen", _fake_urlopen)
    out = cc.query_nvidia_single([{"role": "user", "content": "act"}], max_tokens=30)
    assert out and "darshini" in out
    assert len(calls) == 2  # first key empty -> second key served the call


def test_nvidia_all_keys_down_returns_none(monkeypatch):
    monkeypatch.setattr(cc, "NVIDIA_KEYS", ["nv-dead-key"])
    monkeypatch.setattr(cc, "NV_KEY_ROTATION_INDEX", 0)

    class Down(Exception):
        pass

    def _fake_urlopen(req, timeout=None):
        raise Down("connection refused")

    monkeypatch.setattr(cc.urllib.request, "urlopen", _fake_urlopen)
    assert cc.query_nvidia_single([{"role": "user", "content": "act"}], max_tokens=30) is None


# ---------------------------------------------------------------- output hygiene

def test_clean_llm_output_strips_think_block_and_caps():
    raw = " finaL:  \n(actual answer)  " + "x" * 400
    cleaned = cc.clean_llm_output(raw, max_len=250)
    assert len(cleaned) <= 250
    assert "x" in cleaned
