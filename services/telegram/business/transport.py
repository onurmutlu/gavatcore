"""
Telegram Business Transport Layer
Invokes MTProto requests within the scope of a Business connection.
"""
import logging
from typing import Any, Optional
from telethon import TelegramClient, functions, types
from telethon.errors import RPCError

logger = logging.getLogger(__name__)


class BusinessTransportError(Exception):
    """Raised when Telegram rejects a business message invocation."""
    pass


class BusinessTransport:
    """Handles sending Telegram messages under a connected Business account."""

    def __init__(self, client: Optional[TelegramClient] = None) -> None:
        self.client = client

    async def send_message(
        self,
        connection_id: str,
        chat_id: int,
        text: str,
        reply_to_msg_id: Optional[int] = None,
        dc_id: Optional[int] = None
    ) -> Any:
        """Send a message using InvokeWithBusinessConnectionRequest."""
        if not self.client:
            raise BusinessTransportError("Telegram client is not configured for BusinessTransport")

        try:
            peer = await self.client.get_input_entity(chat_id)
            req = functions.messages.SendMessageRequest(
                peer=peer,
                message=text,
                reply_to=types.InputReplyToMessage(reply_to_msg_id=reply_to_msg_id) if reply_to_msg_id else None
            )
            invoked = functions.InvokeWithBusinessConnectionRequest(
                connection_id=connection_id,
                query=req
            )
            res = await self.client(invoked)
            logger.info("✅ Sent business message to chat %s via connection %s", chat_id, connection_id)
            return res
        except RPCError as exc:
            logger.error("❌ RPC error sending business message to %s: %s", chat_id, exc)
            raise BusinessTransportError(f"Telegram RPC error: {exc}") from exc
        except Exception as exc:
            logger.error("❌ Unexpected error in business transport: %s", exc)
            raise BusinessTransportError(f"Business transport error: {exc}") from exc
