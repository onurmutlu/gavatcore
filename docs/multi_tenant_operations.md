# Multi-tenant operations

The MiniApp treats each Telegram login as the owner of a personal workspace. An
owner or admin can invite another Telegram ID from the **Ekip** tab; the invited
person must log in and accept within seven days before access is granted. One
person may belong to multiple workspaces and switch between them. Membership is
checked against the database on every authenticated API request, so removing a
member invalidates access from previously issued JWTs.

Roles:

- **owner:** full workspace and team management, including admin invitations.
- **admin:** bot onboarding, licensing, automation activation and editor invites.
- **editor:** group selection, templates and DM settings.
- **viewer:** read-only workspace access.

Each connected bot has an `automation_enabled` flag, **off by default**. An
admin may enable it only when the bot has a session, Telegram account ID and
active license. `com.gawatbaba.tenant-supervisor` reconciles enabled bots every
five seconds and runs each in a separate `tenant_bot_worker` process. It stops a
worker when disabled or unlicensed, reports process state through the API and
backs off for 60 seconds after a crash. It never opens the same Telegram account
in two tenant workers. The dedicated Asil Baron worker is excluded.

The generic worker handles incoming private messages and explicit, one-time
group broadcast jobs. It waits 30 seconds before normal DM replies, cancels the
pending reply if a human sends a message, and limits replies to six per hour and
at least one minute apart per chat. An optional first-contact message is sent
once per bot/chat and can contain a tenant-owned service/price menu and a
Telegram group invitation. Grok is used only for later replies when the bot's
GPT add-on is licensed and configured; otherwise the saved welcome message is
used. A recipient can disable further replies with `/ai_off` or `/stop` and
re-enable them with `/ai_on`; the preference survives worker restarts.

Group selections are stored per bot. A broadcast job snapshots at most 100
groups that were explicitly selected and writable when the job was queued. The
worker re-checks selection and write permission before every delivery and logs
each result. Broadcast templates are keyed by workspace, Telegram member and
bot; members sharing a workspace cannot read or change one another's drafts.
Queuing a job always requires an explicit confirmation in the MiniApp and never
sends private messages. Asil Baron's approved recurring campaign remains
separate and never reads tenant drafts.

On macOS, install `deploy/com.gawatbaba.tenant-supervisor.plist` under
`~/Library/LaunchAgents` and bootstrap it with `launchctl`. The API and
supervisor both run `TenantDatabase.initialize()` so existing tenant records are
migrated in place. Worker logs are under `data/runtime/tenant-workers`; the
supervisor status is in `tenant_bot_workers` and available at
`GET /api/bots/{bot_id}/automation`.
