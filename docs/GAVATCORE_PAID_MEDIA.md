# GavatCore Stars Monetization — pilot
The pilot targets only @harikakanalim. This is a separate module from invoice
payments and license activation. Existing license activation branch was merged
into the feature branch, not main. The live /start wording reported by the
operator is not present in the fetched branches; the existing Baron Stars Shop
/start is extended without replacing its catalog or payment flow.

## Configuration (server process environment)
- PAID_MEDIA_OWNER_ID: provisioned numeric SaaS user ID (not Telegram ID).
- PAID_MEDIA_OPERATOR_KEY: randomly generated secret, at least 32 characters.
  Keep it outside source control; the panel asks for it separately from login.
- PAID_MEDIA_CHANNEL_ID: actual negative numeric Telegram channel ID. Obtain
  via getChat and confirm independently it belongs to the intended channel.
- PAID_MEDIA_BOT_TOKEN: dedicated publishing token or same token as the Baron
  Stars Shop if using the file-ID helper. Never put it into the frontend.
- PAID_MEDIA_DB: absolute path on a persistent private volume (SQLite, one host).
- PAID_MEDIA_LIVE: absent/0 by default. Set 1 only after operator approval and
  review of queued posts. The scheduler runs in the SaaS API process. Do not
  enable in local preview.
- Optional config/baron_campaign.json keys: paid_media_panel_url (HTTPS URL
  ending in /panel/#paid-media), paid_media_operator_telegram_id (numeric
  Telegram ID). These are not enabled by default. The existing shop bot replies
  with file IDs only to that Telegram operator in private chat.

Add the publishing bot as channel admin with permission to post. Login at
/panel/, open Premium İçerik Studio, enter the operator key and verify the
channel. Send photo/video to the configured shop bot privately to obtain
file_id values (same bot token required); paste each returned line, up to ten.
Direct browser binary upload is not supported in this pilot. URLs are rejected
to avoid arbitrary retrieval. Select Stars, caption, local time and explicitly
confirm. History records status, date, price, caption and Telegram message ID.
The queue can be cancelled before claim. Posts queued while live mode is off
are not sent until that mode is enabled; review all scheduled records first.
No real Telegram calls in tests.

## Reliability and operational limitations
The SQLite transaction claims each item before sending, so multiple local
workers do not claim the same post. No automatic retry after ambiguous send:
unknown/sending require manual reconciliation against channel history.
A failed permission check marks failed and requires new explicit scheduling.
No purchases/revenue analytics yet; Telegram credits the channel directly.
Use a private persistent volume, TLS, protected server env, and restrict access
to operator credentials. For multi-host deployments migrate the queue to a
shared transactional database first.

API contract: https://core.telegram.org/bots/api#sendpaidmedia
