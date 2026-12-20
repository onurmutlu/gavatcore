# Dating Copilot — local matching engine

This is an opt-in prototype, **not a Telegram member scraper**. It has no real
members until adults explicitly register. No messages, contact requests on
Telegram, private data extraction, paid content or automatic flirting.

Default discovery preference is ages 18–49. Participants self-declare gender,
age, preferences, broad country, language and interests. All countries and
languages are eligible; shared interests/languages and country only affect
ranking. Both participants' discovery preferences must be compatible. An
explicit like from both sides is required for a match. Blocking removes likes
and prevents future discovery; withdrawal deletes profile and relationships.

Run deterministic synthetic tests:

```sh
python -m unittest discover -s tools -p test_dating_copilot.py -v
```

Run a synthetic example:

```sh
PYTHONPATH=tools python - <<'PY'
from dating_copilot import DatingStore, Profile
s = DatingStore()
a, a_token = s.register(Profile("Demo A",46,"man",("woman",),languages=("tr","ru")),
                       opt_in=True, adult_confirmed=True)
b, b_token = s.register(Profile("Demo B",35,"woman",("man",),languages=("ru",)),
                       opt_in=True, adult_confirmed=True)
print(s.discover(a_token))
print(s.like(a_token,b)) # False, waiting for mutual interest
print(s.like(b_token,a)) # True
s.close()
PY
```

Use only synthetic records in this prototype. Adult status and noncommercial
intent are self-declarations, not identity or safety verification. Before
production, add age assurance, account verification, API auth/rate limiting,
abuse moderation, encrypted storage, retention/consent records and scalable
querying. No live bot integration or messaging is implemented.
