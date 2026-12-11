import runpy
import unittest
from pathlib import Path
validate = runpy.run_path(str(Path(__file__).resolve().parents[1]/"infrastructure/docker/paid-media-entrypoint.py"))["validate_env"]

class EntryPoint(unittest.TestCase):
    def test_missing_secret_fails(self):
        with self.assertRaises(ValueError):
            validate({})
    def test_staging_and_live_checks(self):
        env = {"JWT_SECRET_KEY":"x"*40,"SECRET_KEY":"y"*40,"PAID_MEDIA_OPERATOR_KEY":"z"*40,
               "DATABASE_URL":"sqlite+aiosqlite:////tmp/test.sqlite3","PAID_MEDIA_OWNER_ID":"7","PAID_MEDIA_LIVE":"0"}
        validate(env)
        env["PAID_MEDIA_LIVE"]="1"
        with self.assertRaises(ValueError): validate(env)
        env.update(PAID_MEDIA_CHANNEL_ID="-100123",PAID_MEDIA_BOT_TOKEN="123:fake")
        validate(env)
