# Closed pilot integration
Route: /miniapp/dating.html (linked from MiniApp home). API: /api/dating.
The API is disabled unless DATING_PILOT_ENABLED=1, DATING_PILOT_SECRET is
a dedicated random stable secret of >=32 characters and
DATING_PILOT_REVIEWED_ADULT_IDS contains comma-separated adult-reviewed
Telegram IDs. Keep these values out of Git. Never add IDs without an actual
age eligibility review and voluntary opt-in process. The separate Telegram
initData signature check does not trust panel admin login identities.
The SQLite database is separate from the panel DB and stored under DATA_DIR.
Use a stable secret (rotating it requires a migration or profile reset).
Enable only for a controlled, consent-based pilot after operator review.
No fake profiles, no automatic messages, no external profile collection.
Before wider launch: age assurance, abuse reporting/moderation, rate limits,
retention and data access review, independent security and deployment testing.
Remove access by removing ID from allowlist, and fulfill deletion requests
through a controlled admin process if the account cannot sign in.
Run: PYTHONPATH=.:tools python -m unittest discover -s tools -p 'test_dating*.py'
