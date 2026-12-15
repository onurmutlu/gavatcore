"""TDLib transport tests use a fake native boundary, never Telegram sessions."""

import asyncio
import queue

import pytest

from services.telegram.tdlib.client import TDLibAccount, TDLibError, TDLibRuntime


class FakeNative:
    def __init__(self):
        self.next_id = 0
        self.incoming = queue.Queue()
        self.sent = []
        self.states = {}

    def create_client_id(self):
        self.next_id += 1
        self.states[self.next_id] = "authorizationStateWaitTdlibParameters"
        return self.next_id

    def send(self, client_id, data):
        self.sent.append((client_id, data))
        kind = data["@type"]
        if kind == "setTdlibParameters":
            self.states[client_id] = "authorizationStateWaitPhoneNumber"
        elif kind == "setAuthenticationPhoneNumber":
            self.states[client_id] = "authorizationStateWaitCode"
        elif kind == "checkAuthenticationCode":
            self.states[client_id] = "authorizationStateReady"
        result_type = self.states[client_id] if kind == "getAuthorizationState" else "ok"
        self.incoming.put({"@client_id": client_id, "@extra": data["@extra"], "@type": result_type})
        if kind == "close":
            self.incoming.put({
                "@client_id": client_id, "@type": "updateAuthorizationState",
                "authorization_state": {"@type": "authorizationStateClosed"},
            })

    def receive(self, timeout):
        try:
            return self.incoming.get(timeout=timeout)
        except queue.Empty:
            return None


@pytest.mark.asyncio
async def test_tdlib_request_updates_and_tenant_isolation(tmp_path):
    native = FakeNative()
    runtime = TDLibRuntime(native)
    first = TDLibAccount(1, 11, 12345, "api-hash", "m" * 32, runtime, tmp_path)
    second = TDLibAccount(2, 11, 12345, "api-hash", "m" * 32, runtime, tmp_path)
    try:
        assert await first.start() == "authorizationStateWaitPhoneNumber"
        assert await second.start() == "authorizationStateWaitPhoneNumber"
        assert first.database_directory != second.database_directory
        assert first._database_key() != second._database_key()
        assert all(call[1].get("use_test_dc") is False for call in native.sent if call[1]["@type"] == "setTdlibParameters")
        with pytest.raises(TDLibError, match="yetkilendirilmedi"):
            await first.send_text(123, "Merhaba")
        assert await first.set_phone("+905551112233") == "authorizationStateWaitCode"
        assert await first.check_code("12345") == "authorizationStateReady"
        assert (await first.send_text(123, "Merhaba"))["@type"] == "ok"
        assert second.authorization_state == "authorizationStateWaitPhoneNumber"
        native.incoming.put({"@client_id": second.client_id, "@type": "updateNewMessage", "message": {"id": 9}})
        assert (await second.next_update(1))["message"]["id"] == 9
        with pytest.raises(asyncio.TimeoutError):
            await first.next_update(0.05)
    finally:
        await first.close()
        await second.close()
        await runtime.stop()
