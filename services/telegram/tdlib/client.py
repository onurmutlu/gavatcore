"""Minimal async TDLib JSON transport using the current td_create_client_id API.

One runtime owns the process-wide td_receive loop. TDLib databases are per account;
Telethon StringSession data is deliberately never imported into them.
"""

from __future__ import annotations

import asyncio
import base64
import ctypes
import ctypes.util
import hashlib
import hmac
import json
import os
import uuid
from pathlib import Path
from typing import Any, Optional


class TDLibError(RuntimeError):
    pass


class TDJsonNative:
    """Small ctypes boundary around TDLib's non-deprecated JSON C interface."""

    def __init__(self, library_path: Optional[str] = None) -> None:
        path = library_path or os.getenv("TDLIB_LIBRARY_PATH") or ctypes.util.find_library("tdjson")
        if not path:
            for candidate in (
                "/opt/homebrew/opt/tdlib/lib/libtdjson.dylib",
                "/usr/local/opt/tdlib/lib/libtdjson.dylib",
            ):
                if Path(candidate).is_file():
                    path = candidate
                    break
        if not path:
            raise TDLibError("libtdjson bulunamadı; TDLib kurulmadan mevcut botlar değiştirilmez")
        try:
            library = ctypes.CDLL(path)
            library.td_create_client_id.argtypes = []
            library.td_create_client_id.restype = ctypes.c_int
            library.td_send.argtypes = [ctypes.c_int, ctypes.c_char_p]
            library.td_send.restype = None
            library.td_receive.argtypes = [ctypes.c_double]
            library.td_receive.restype = ctypes.c_char_p
            library.td_execute.argtypes = [ctypes.c_char_p]
            library.td_execute.restype = ctypes.c_char_p
        except (OSError, AttributeError) as exc:
            raise TDLibError("TDLib JSON C arayüzü yüklenemedi") from exc
        self.library = library
        # TDLib defaults to verbose stderr logging, which can expose message or
        # authorization details. Lower it before creating any account client.
        quiet = library.td_execute(b'{"@type":"setLogVerbosityLevel","new_verbosity_level":1}')
        if not quiet or json.loads(quiet.decode("utf-8")).get("@type") != "ok":
            raise TDLibError("TDLib güvenli log seviyesi ayarlanamadı")

    def create_client_id(self) -> int:
        return int(self.library.td_create_client_id())

    def send(self, client_id: int, data: dict[str, Any]) -> None:
        self.library.td_send(client_id, json.dumps(data, ensure_ascii=False).encode("utf-8"))

    def receive(self, timeout: float) -> Optional[dict[str, Any]]:
        # Copy the returned bytes before another td_receive invalidates its pointer.
        raw = self.library.td_receive(timeout)
        return json.loads(raw.decode("utf-8")) if raw else None

    def version(self) -> str:
        """getOption(version) is documented as safe to execute synchronously."""
        raw = self.library.td_execute(b'{"@type":"getOption","name":"version"}')
        if not raw:
            raise TDLibError("TDLib sürüm bilgisi alınamadı")
        result = json.loads(raw.decode("utf-8"))
        if result.get("@type") != "optionValueString":
            raise TDLibError("TDLib sürüm yanıtı beklenmedik biçimde")
        return str(result["value"])


class TDLibRuntime:
    """Correlates @extra responses and dispatches ordered updates by client id."""

    def __init__(self, native: Optional[TDJsonNative] = None) -> None:
        self.native = native or TDJsonNative()
        self._pending: dict[tuple[int, str], asyncio.Future[dict[str, Any]]] = {}
        self._updates: dict[int, asyncio.Queue[dict[str, Any]]] = {}
        self._pump_task: Optional[asyncio.Task[None]] = None

    async def start(self) -> None:
        if self._pump_task is None:
            self._pump_task = asyncio.create_task(self._pump())

    def open_client(self) -> int:
        client_id = self.native.create_client_id()
        if client_id <= 0 or client_id in self._updates:
            raise TDLibError("TDLib geçerli, tekil bir client ID vermedi")
        self._updates[client_id] = asyncio.Queue()
        return client_id

    async def request(self, client_id: int, kind: str, timeout: float = 30, **fields: Any) -> dict[str, Any]:
        if client_id not in self._updates:
            raise TDLibError("TDLib istemcisi açık değil")
        await self.start()
        extra = uuid.uuid4().hex
        future: asyncio.Future[dict[str, Any]] = asyncio.get_running_loop().create_future()
        key = (client_id, extra)
        self._pending[key] = future
        try:
            self.native.send(client_id, {"@type": kind, "@extra": extra, **fields})
            result = await asyncio.wait_for(future, timeout)
        finally:
            self._pending.pop(key, None)
        if result.get("@type") == "error":
            raise TDLibError(f"TDLib {kind} hatası: {result.get('code', '?')} {result.get('message', '')}")
        return result

    async def next_update(self, client_id: int, timeout: Optional[float] = None) -> dict[str, Any]:
        if client_id not in self._updates:
            raise TDLibError("TDLib istemcisi açık değil")
        queue = self._updates[client_id]
        return await asyncio.wait_for(queue.get(), timeout) if timeout is not None else await queue.get()

    async def _pump(self) -> None:
        try:
            while True:
                message = await asyncio.to_thread(self.native.receive, 0.25)
                if not message:
                    continue
                client_id = int(message.get("@client_id", 0))
                extra = message.get("@extra")
                if extra is not None:
                    future = self._pending.get((client_id, str(extra)))
                    if future and not future.done():
                        future.set_result(message)
                elif client_id in self._updates:
                    self._updates[client_id].put_nowait(message)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            for future in self._pending.values():
                if not future.done():
                    future.set_exception(TDLibError("TDLib alım döngüsü durdu"))
            raise TDLibError("TDLib alım döngüsü durdu") from exc

    async def stop(self) -> None:
        if self._pump_task:
            self._pump_task.cancel()
            try:
                await self._pump_task
            except asyncio.CancelledError:
                pass
            self._pump_task = None


_runtime: Optional[TDLibRuntime] = None


def get_runtime() -> TDLibRuntime:
    """One td_receive loop per process, even with multiple tenant accounts."""
    global _runtime
    if _runtime is None:
        _runtime = TDLibRuntime()
    return _runtime


class TDLibAccount:
    """Independent TDLib authorization/database for a single tenant account."""

    def __init__(
        self, tenant_id: int, account_id: int, api_id: int, api_hash: str,
        master_key: str, runtime: Optional[TDLibRuntime] = None,
        storage_root: Optional[Path] = None, use_test_dc: bool = False,
    ) -> None:
        if min(tenant_id, account_id, api_id) <= 0 or not api_hash or len(master_key) < 32:
            raise ValueError("TDLib tenant, hesap, API bilgileri ve en az 32 karakterlik şifreleme anahtarı gerekli")
        self.tenant_id = tenant_id
        self.account_id = account_id
        self.api_id = api_id
        self.api_hash = api_hash
        self.master_key = master_key
        self.runtime = runtime or get_runtime()
        root = storage_root or Path(__file__).resolve().parents[3] / "data" / "runtime" / "tdlib"
        self.database_directory = root / f"tenant-{tenant_id}" / f"account-{account_id}"
        self.use_test_dc = use_test_dc
        self.client_id: Optional[int] = None
        self.authorization_state = "unknown"

    def _database_key(self) -> str:
        context = f"tdlib:{self.tenant_id}:{self.account_id}".encode("ascii")
        derived = hmac.new(self.master_key.encode("utf-8"), context, hashlib.sha256).digest()
        return base64.b64encode(derived).decode("ascii")

    async def start(self) -> str:
        if self.client_id is not None:
            return self.authorization_state
        self.database_directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        os.chmod(self.database_directory, 0o700)
        self.client_id = self.runtime.open_client()
        state = await self.runtime.request(self.client_id, "getAuthorizationState")
        self.authorization_state = state.get("@type", "unknown")
        if self.authorization_state == "authorizationStateWaitTdlibParameters":
            await self.runtime.request(
                self.client_id, "setTdlibParameters",
                use_test_dc=self.use_test_dc,
                database_directory=str(self.database_directory),
                files_directory=str(self.database_directory / "files"),
                database_encryption_key=self._database_key(),
                use_file_database=True, use_chat_info_database=True,
                use_message_database=True, use_secret_chats=False,
                api_id=self.api_id, api_hash=self.api_hash,
                system_language_code="tr", device_model="GavatCore TDLib",
                system_version="1", application_version="GavatCore/1",
            )
            state = await self.runtime.request(self.client_id, "getAuthorizationState")
            self.authorization_state = state.get("@type", "unknown")
        return self.authorization_state

    async def set_phone(self, phone_number: str) -> str:
        return await self._authorize("setAuthenticationPhoneNumber", phone_number=phone_number)

    async def check_code(self, code: str) -> str:
        return await self._authorize("checkAuthenticationCode", code=code)

    async def check_password(self, password: str) -> str:
        return await self._authorize("checkAuthenticationPassword", password=password)

    async def _authorize(self, kind: str, **fields: Any) -> str:
        if self.client_id is None:
            raise TDLibError("Önce TDLib hesabını başlatın")
        await self.runtime.request(self.client_id, kind, **fields)
        state = await self.runtime.request(self.client_id, "getAuthorizationState")
        self.authorization_state = state.get("@type", "unknown")
        return self.authorization_state

    async def send_text(self, chat_id: int, text: str) -> dict[str, Any]:
        if self.client_id is None or self.authorization_state != "authorizationStateReady":
            raise TDLibError("TDLib hesabı yetkilendirilmedi")
        if not chat_id or not text.strip():
            raise ValueError("Geçerli sohbet ve mesaj gerekli")
        return await self.runtime.request(
            self.client_id, "sendMessage", chat_id=chat_id,
            input_message_content={
                "@type": "inputMessageText",
                "text": {"@type": "formattedText", "text": text.strip(), "entities": []},
            },
        )

    async def next_update(self, timeout: Optional[float] = None) -> dict[str, Any]:
        if self.client_id is None:
            raise TDLibError("TDLib hesabı açık değil")
        update = await self.runtime.next_update(self.client_id, timeout)
        if update.get("@type") == "updateAuthorizationState":
            self.authorization_state = update.get("authorization_state", {}).get("@type", "unknown")
        return update

    async def close(self) -> None:
        if self.client_id is not None:
            client_id = self.client_id
            await self.runtime.request(client_id, "close")
            # TDLib persists its local database only after the Closed update.
            deadline = asyncio.get_running_loop().time() + 10
            while self.authorization_state != "authorizationStateClosed":
                remaining = deadline - asyncio.get_running_loop().time()
                if remaining <= 0:
                    raise TDLibError("TDLib istemcisi zamanında kapanmadı")
                update = await self.next_update(remaining)
                if update.get("@type") == "updateAuthorizationState" and update.get(
                    "authorization_state", {}
                ).get("@type") == "authorizationStateClosed":
                    break
            self.client_id = None
            self.runtime._updates.pop(client_id, None)
