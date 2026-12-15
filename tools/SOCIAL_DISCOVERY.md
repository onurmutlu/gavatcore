# Social Discovery — offline MVP

Existing `arayis_market_scan.py` produces aggregate group reports. This module
reads an existing JSON report; it never connects to Telegram or sends a message.

1. Use an authorized aggregate report containing public groups only. Do not
   collect private chats or individual profiles for this feature.
2. Copy `social_discovery_reviews.example.json` to a local review file. The
   three handles are unverified discovery candidates, not endorsements. Set each
   field to true only after reviewing the public group rules and moderation.
3. Run:

   ```sh
   python tools/social_discovery.py path/to/report.json path/to/reviews.json
   python -m unittest discover -s tools -p test_social_discovery.py -v
   ```

The report needs group username, status, truncated, messages,
messages_per_day, reply_share_pct, link_share_pct and price_share_pct.
It excludes non-allowlisted groups and declines scoring if the review or sample
is incomplete. Scores are heuristic: 40% inverse price mentions; 20% inverse
link mentions; 30% reply share; 10% activity (saturates at 30 messages/day).
Price and link mentions are proxies, not proof of advertising. Replies are
not proof of authentic conversation; no member age or identity is verified.
Manual review and individual consent remain necessary.

No deployment, crawling, bot operation, automatic DMs or member targeting is
included. Tests use synthetic data only.
