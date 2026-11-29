"""Invariant tests for the tool-payload filter (filterToolPayloads, risa-ai#666).

Terminal transcripts and tool results can arrive as either side of sync_turn. Left verbatim,
Honcho's observation deriver turns the payload into statements about the human. These tests
assert on what a turn RECORDS — not on helper internals — so the contract lives at the write seam.
"""

from unittest.mock import MagicMock

from plugins.memory.honcho import HonchoMemoryProvider
from plugins.memory.honcho.client import HonchoClientConfig


def _provider() -> HonchoMemoryProvider:
    p = HonchoMemoryProvider()
    p._config = HonchoClientConfig()
    p._manager = MagicMock()
    p._session_key='***'
    p._session_initialized = True
    p._sync_thread = None
    return p


class TestSyncTurnToolPayloadFilter:

    def test_tool_payload_turn_records_nothing(self):
        p = _provider()
        user = "rene@homevm:~$ sudo tailscale set --accept-dns=true\n[sudo] password for rene: "
        assistant = ("Traceback (most recent call last):\n"
                     '  File "/srv/app/x.py", line 3, in <module>\n'
                     "json.decoder.JSONDecodeError: Expecting value: line 1 column 1")
        p.sync_turn(user, assistant)
        if p._sync_thread is not None:
            p._sync_thread.join(timeout=5)
        p._manager.get_or_create.assert_not_called()
        p._manager.save.assert_not_called()

    def test_mixed_turn_records_only_the_conversational_side_verbatim(self):
        p = _provider()
        user = "Why did the DNS setting not stick after reboot?"
        assistant = "rene@homevm:~$ resolvectl status\nGlobal\nDNS servers: 100.100.100.100"
        p.sync_turn(user, assistant)
        if p._sync_thread is not None:
            p._sync_thread.join(timeout=5)
        session = p._manager.get_or_create.return_value
        recorded = [(c.args[0], c.args[1]) for c in session.add_message.call_args_list]
        assert recorded == [("user", user)]
        p._manager.save.assert_called_once_with(session)
