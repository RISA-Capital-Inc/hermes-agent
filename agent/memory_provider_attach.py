"""Re-attach the configured memory provider when a session is resumed (risa-ai#712).

The external memory provider is bound once, when an agent is constructed. A session that keeps
its id across a process restart (a gateway chat picked up after a restart, a Desktop/TUI session
reopened, ``--resume``) is re-attached through a *new* agent build in the *new* process, and the
resumed agent must end up writing to the SAME provider-side session it used before the restart
— never a forked one.

Two silent failures live here, and both stay silent without this module:

* the build finished without any provider (a handed-back manager with no providers, a provider
  that failed to load during a transient startup, a skip path) — turns are written nowhere and
  nothing is raised;
* a provider is attached but no write ever lands — same symptom, one layer down.

This module owns the re-attach and the one INFO line that makes "no provider here" visible. It
does not touch the provider's guards, retries, bisect behaviour or write batching.
"""

from __future__ import annotations

import logging
import threading
from typing import Any, List, Optional

logger = logging.getLogger(__name__)

# A stored *turn* is a prompt row AND its answer row. A fresh TUI/Desktop chat stores the
# submitted prompt before the agent build, so a 1-message session is a new session, not a resume.
_RESUMED_MIN_MESSAGES = 2

# The api_server rebuilds an agent on every request, so an undeduped notice would print once per
# turn. One line per session per process is the contract.
_reported_providerless: set = set()
_reported_lock = threading.Lock()
_REPORTED_MAX = 1024


def stored_message_count(agent: Any) -> int:
    """Messages stored for ``agent.session_id``; 0 when no store/row is readable. Never raises."""
    db = getattr(agent, "_session_db", None)
    session_id = str(getattr(agent, "session_id", "") or "")
    if db is None or not session_id:
        return 0
    counter = getattr(db, "message_count", None)
    if not callable(counter):
        return 0
    try:
        return max(0, int(counter(session_id) or 0))
    except Exception:
        return 0


def attached_provider_names(agent: Any) -> List[str]:
    """Names of the providers currently bound to this agent's manager ([] when none)."""
    manager = getattr(agent, "_memory_manager", None)
    if manager is None:
        return []
    try:
        return [str(getattr(p, "name", "") or "") for p in (getattr(manager, "providers", None) or [])]
    except Exception:
        return []


def _configured_provider_name(mem_config: Optional[dict], provider_name: Optional[str]) -> str:
    if provider_name:
        return str(provider_name).strip()
    if isinstance(mem_config, dict):
        return str(mem_config.get("provider", "") or "").strip()
    return ""


def _rebind(agent: Any, provider_name: str, platform: Optional[str]) -> bool:
    """Load the configured provider and bind it to this agent's existing session id.

    Returns True when a provider ends up attached. Reuses the SAME ``agent.session_id`` and the
    same init kwargs the original build used, so the provider resolves the same session identity
    it did before the restart (no fork).
    """
    try:
        from agent.memory_manager import MemoryManager
        from agent.memory_provider import is_core_memory_provider
        from plugins.memory import load_memory_provider

        if is_core_memory_provider(provider_name):
            return bool(attached_provider_names(agent))
        provider = load_memory_provider(provider_name)
        if provider is None or not provider.is_available():
            return False
        manager = getattr(agent, "_memory_manager", None)
        if manager is None:
            manager = MemoryManager()
            agent._memory_manager = manager
        manager.add_provider(provider)
        if not getattr(manager, "providers", None):
            return False
        from agent.agent_init import _memory_provider_init_kwargs

        manager.initialize_all(**_memory_provider_init_kwargs(agent, platform))
        return bool(attached_provider_names(agent))
    except Exception as exc:  # fail open: a provider failure never blocks the turn
        logger.debug("Memory provider '%s' re-attach on resume failed: %s", provider_name, exc)
        return False


def ensure_memory_provider_attached(
    agent: Any, *, provider_name: Optional[str] = None, platform: Optional[str] = None,
    mem_config: Optional[dict] = None,
) -> bool:
    """Guarantee a resumed session has its provider bound; say once when it has none.

    Called from the agent-construction path (``agent.agent_init._init_memory``), which is the one
    place every surface re-attaches an agent — a gateway turn after a restart, a Desktop/TUI
    resume, a CLI ``--resume``. A provider already attached is left untouched. A session that
    continues a stored transcript and lost its provider is re-attached against its own session id.
    Exactly one INFO record is emitted when nothing is attached (session id, configured provider,
    platform, resumed flag — no message content, no secrets).
    """
    if attached_provider_names(agent):
        return True
    name = _configured_provider_name(mem_config, provider_name)
    resumed = stored_message_count(agent) >= _RESUMED_MIN_MESSAGES
    session_id = str(getattr(agent, "session_id", "") or "")
    if resumed and name and _rebind(agent, name, platform):
        logger.info(
            "Memory provider '%s' re-attached on session resume (session=%s platform=%s)",
            name, session_id, platform or "",
        )
        return True
    _report_providerless_once(session_id, name, platform, resumed)
    return False


def _report_providerless_once(session_id: str, name: str, platform: Optional[str], resumed: bool) -> None:
    """One INFO line per session per process when nothing is attached — no content, no secrets."""
    key = session_id or "<no-session>"
    with _reported_lock:
        if key in _reported_providerless:
            return
        if len(_reported_providerless) >= _REPORTED_MAX:
            _reported_providerless.clear()
        _reported_providerless.add(key)
    logger.info(
        "No memory provider attached for session %s (configured=%s platform=%s resumed=%s)",
        key, name or "none", platform or "", resumed,
    )
