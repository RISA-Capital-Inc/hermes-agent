"""risa-ai#712 invariants: a resumed session keeps its memory provider and its write path.

Behaviour contracts only — no counts, model names or config versions are pinned. The tests drive
the real agent-construction path (``agent.agent_init._init_memory``, the one place every surface
re-attaches an agent) and the real sync seam, with a fake provider: no network, no client data.
"""

import logging

from agent import agent_init
from agent.memory_manager import MemoryManager

_MEMORY_OFF = {"memory": {"provider": "", "memory_enabled": False, "user_profile_enabled": False}}


class FakeProvider:
    """Minimal memory provider: records what the host asked of it."""

    def __init__(self, name="fake", fail_writes=False):
        self.name = name
        self.fail_writes = fail_writes
        self.initialized_sessions = []
        self.saved = []

    def is_available(self):
        return True

    def get_tool_schemas(self):
        return []

    def initialize(self, session_id, **kwargs):
        self.initialized_sessions.append(session_id)

    def sync_turn(self, user_content, assistant_content, *, session_id="", **kwargs):
        if self.fail_writes:
            raise RuntimeError("backend down")
        self.saved.append((session_id, user_content, assistant_content))

    def shutdown(self):
        pass


class _StubDb:
    def __init__(self, stored_messages):
        self._stored = stored_messages

    def message_count(self, session_id):
        return self._stored

    def get_session_title(self, session_id):
        return None


class StubAgent:
    """An agent-shaped object: only the attributes the attach and init paths read."""

    def __init__(self, session_id, stored_messages, manager=None):
        self.session_id = session_id
        self._memory_manager = manager
        self._session_db = _StubDb(stored_messages)
        self.session_cwd = ""
        self.enabled_toolsets = []
        self.disabled_toolsets = []
        self._emit_warning = lambda *args, **kwargs: None
        self._emit_status = lambda *args, **kwargs: None
        self._emit_startup_warning = lambda *args, **kwargs: None

    def __getattr__(self, name):
        # Identity/optional agent attributes the init-kwargs builder probes.
        if name.startswith("_"):
            return None
        raise AttributeError(name)


def _rebuild(agent, config, manager=None):
    """Run the real agent-construction memory step for a resumed build."""
    agent_init._init_memory(agent, config, skip_memory=False, platform="desktop", memory_manager=manager)


def test_resumed_session_rebinds_provider_to_its_own_session_id(monkeypatch):
    """The restart path resumes with an empty manager; the provider must come back on the SAME id."""
    provider = FakeProvider()
    monkeypatch.setattr(
        "plugins.memory.load_memory_provider",
        lambda name, **kwargs: provider if name == "fake" else None,
    )
    config = {"memory": {"provider": "fake", "memory_enabled": False, "user_profile_enabled": False}}
    # A resumed build that lost its provider: the handed-back manager carries no providers.
    resumed = StubAgent("20261130_215953_113179", stored_messages=382, manager=MemoryManager())

    _rebuild(resumed, config, manager=resumed._memory_manager)

    assert [p.name for p in resumed._memory_manager.providers] == ["fake"]
    # Re-bound to the id the session used before the restart — never a forked one.
    assert provider.initialized_sessions == ["20261130_215953_113179"]

    resumed._memory_manager.sync_all(
        "a question", "an answer", session_id=resumed.session_id, messages=[{}] * 382,
    )
    assert resumed._memory_manager.flush_pending(timeout=5)

    assert provider.saved, "the resumed session's write path must be invoked"
    assert provider.saved[-1][0] == "20261130_215953_113179"


def test_no_provider_and_zero_writes_are_reported_once_with_counts(caplog):
    """A session with nothing attached says so once; a provider that lands no write warns once."""
    caplog.set_level(logging.DEBUG)

    fresh = StubAgent("sess-712-visibility", stored_messages=0)
    _rebuild(fresh, _MEMORY_OFF)
    # A rebuild per request must not reprint it: one line per session, not one per turn.
    _rebuild(StubAgent("sess-712-visibility", stored_messages=0), _MEMORY_OFF)
    notices = [r.getMessage() for r in caplog.records if "No memory provider attached" in r.getMessage()]
    assert len(notices) == 1
    assert "sess-712-visibility" in notices[0]

    manager = MemoryManager()
    manager.add_provider(FakeProvider(fail_writes=True))
    manager.sync_all("a question", "an answer", session_id="sess-712-visibility", messages=[{}, {}])
    assert manager.flush_pending(timeout=5)

    warnings = [r.getMessage() for r in caplog.records if "0 successful memory writes" in r.getMessage()]
    assert len(warnings) == 1
    assert "sess-712-visibility" in warnings[0]
    assert "2 messages" in warnings[0]
