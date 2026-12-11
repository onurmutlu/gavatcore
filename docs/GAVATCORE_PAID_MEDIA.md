# GavatCore Stars Monetization — Sprint 02 release candidate

Pilot: @harikakanalim. The existing Stars invoice shop, licenses and Grok
services remain independent. No live Telegram content is sent by the RC tests.

## Operator workflow
1. Login to the existing web panel at /panel/#paid-media, enter the separate
   operator key, and verify channel rights.
2. Upload JPEG/PNG (10 MiB each) or MP4 (20 MiB each) by file picker or drag/drop.
   The total locally uploaded content in a post is capped at 40 MiB, up to 10
   items; the private library is capped at 250 MiB. File signatures are checked,
   not full codec decoding; Telegram remains the final format validator.
3. Preview uploads, reuse a library item or paste the existing publishing bot's
   file_id, then set Stars (1–25,000), caption and local time. Save a draft.
4. A separate approval is required even when live mode is enabled. Check the
   draft price, caption and date, then approve it. Cancel before worker claim
   if needed. A draft never sends automatically when the live switch changes.
5. History counts the latest 100 posts, not sales. Telegram credits channel
   proceeds directly to the channel; do not infer purchases from post prices
   or the bot's own Stars transactions.

## Existing shop integration
Optional config/baron_campaign.json keys: paid_media_panel_url (HTTPS URL
ending in /panel/#paid-media), paid_media_operator_telegram_id (numeric
Telegram ID). The shop bot replies with file IDs only to that operator
in private chat if the same bot token is used; browser uploads work with a
dedicated publishing bot. The reported live /start wording did not match the
fetched source; the repo's existing Stars Shop menu integration is retained.

## Deploy to a staging/production host
Keep the current userbot/shop processes running separately. The RC Docker
image contains the SaaS API/panel, not the full bot engine. Do not replace an
all-in-one deployment with this image.

- Provision the existing SaaS database and operator user ID, a private
  persistent queue volume and a TLS reverse proxy.
- Copy infrastructure/docker/paid-media.env.template to a private absolute path
  outside Git. chmod 600; fill real values. Generate independent random
  secrets with openssl rand -hex 32 (never commit or expose them).
- Use the existing JWT/SECRET keys if replacing an existing API instance
  whose sessions must remain valid. Confirm DB backup before deploying.
- Keep PAID_MEDIA_LIVE=0 for staging. Add publishing bot as channel admin
  with posting permission; configure verified numeric channel ID and token.
- Start the isolated panel:
  ```sh
  export PAID_MEDIA_ENV_FILE=/absolute/private/paid-media.env
  docker compose -f infrastructure/docker/compose.paid-media.yml build
  docker compose -f infrastructure/docker/compose.paid-media.yml up -d
  curl --fail http://127.0.0.1:18082/health
  ```
- Proxy the same-origin /panel and /api routes over HTTPS with an upload size
  limit of at least 20 MiB, 120-second request timeout, auth/rate limits, and
  restrict access to intended operators. The Compose port is loopback only.
- Verify channel in panel, create draft and confirm it stays draft.
  Only after operator approval set PAID_MEDIA_LIVE=1 and recreate the panel
  container. Approve each intended post separately. No real test charge or
  live post is required to perform the previous checks.

## Reliability and rollback
SQLite queue and media library must reside on one private persistent volume.
One host only. The scheduler claims rows transactionally; no automatic retry
after an ambiguous send. "unknown" or "sending" require inspection of the
real channel to avoid duplicate publication. Posts overdue by >5 minutes
return to draft for review. Migration from Sprint 01 moves preexisting
scheduled posts to draft once; backups of the queue should include the media
blobs and request records. Cancel and remove unused media through the panel.
For rollback first disable live mode, stop the panel, preserve the volume and
restore the prior release/configuration as appropriate; do not run Sprint 01
against an active Sprint 02 queue without review. No automatic live deployment.

## Verification
```sh
python -m pip install -r gavatcore-api/requirements-panel.txt httpx telethon portalocker
npm --prefix gavatcore-api/frontend run build
for test in test_paid_media_pilot test_paid_media_api test_baron_campaign test_baron_licenses test_license_expiry test_paid_media_entrypoint; do
  python -m unittest discover -s tests -p "$test.py" -q || exit 1
done
```
Dedicated GitHub Actions job builds and tests the branch; no deploy credentials.

Telegram API contract: https://core.telegram.org/bots/api#sendpaidmedia
