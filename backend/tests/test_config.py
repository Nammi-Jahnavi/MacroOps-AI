import os
import unittest
from pathlib import Path
from unittest.mock import patch

from pydantic import SecretStr

from app.core.config import BACKEND_ENV_FILE, EXPECTED_DATABASE_NAME, Settings


class SettingsTests(unittest.TestCase):
    def make_settings(self, database_url: str, **overrides) -> Settings:
        values = {
            "DATABASE_URL": database_url,
            "GEMINI_API_KEY": "test-key",
        }
        values.update(overrides)
        return Settings(
            _env_file=None,
            **values,
        )

    def test_env_file_is_anchored_to_backend_directory(self):
        expected_path = Path(__file__).resolve().parents[1] / ".env"

        self.assertEqual(BACKEND_ENV_FILE, expected_path)
        self.assertTrue(BACKEND_ENV_FILE.is_absolute())
        self.assertEqual(Settings.model_config["env_file"], BACKEND_ENV_FILE)

    def test_accepts_postgresql_url_for_expected_database(self):
        settings = self.make_settings(
            "postgresql+psycopg://user:secret@localhost:5432/"
            f"{EXPECTED_DATABASE_NAME}"
        )

        self.assertEqual(settings.DATABASE_URL.split("/")[-1], EXPECTED_DATABASE_NAME)
        self.assertNotIn("secret", repr(settings))

    def test_rejects_missing_database_url_without_echoing_values(self):
        with patch.dict(os.environ, {"GEMINI_API_KEY": "test-key"}, clear=True):
            with self.assertRaises(RuntimeError) as error:
                Settings(_env_file=None)

        self.assertIn("DATABASE_URL", str(error.exception))
        self.assertNotIn("test-key", str(error.exception))

    def test_rejects_wrong_database_without_echoing_url(self):
        database_url = (
            "postgresql+psycopg://user:secret@localhost:5432/other_database"
        )

        with self.assertRaises(RuntimeError) as error:
            self.make_settings(database_url)

        self.assertIn(EXPECTED_DATABASE_NAME, str(error.exception))
        self.assertNotIn(database_url, str(error.exception))
        self.assertNotIn("secret", str(error.exception))

    def test_rejects_malformed_url_without_echoing_url(self):
        database_url = "not a valid URL: user:secret"

        with self.assertRaises(RuntimeError) as error:
            self.make_settings(database_url)

        self.assertIn(EXPECTED_DATABASE_NAME, str(error.exception))
        self.assertNotIn(database_url, str(error.exception))
        self.assertNotIn("secret", str(error.exception))

    def test_rejects_non_postgresql_url(self):
        with self.assertRaisesRegex(RuntimeError, "must target PostgreSQL"):
            self.make_settings(f"sqlite:///{EXPECTED_DATABASE_NAME}")

    def test_write_token_is_optional_and_hidden_from_settings_repr(self):
        settings = self.make_settings(
            "postgresql+psycopg://user:secret@localhost:5432/"
            f"{EXPECTED_DATABASE_NAME}",
            WRITE_API_TOKEN="a" * 40,
        )

        self.assertIsInstance(settings.WRITE_API_TOKEN, SecretStr)
        self.assertNotIn("a" * 40, repr(settings))

    def test_empty_write_token_disables_writes_and_short_token_is_rejected(self):
        settings = self.make_settings(
            "postgresql+psycopg://user:secret@localhost:5432/"
            f"{EXPECTED_DATABASE_NAME}",
            WRITE_API_TOKEN="",
        )
        self.assertIsNone(settings.WRITE_API_TOKEN)

        with self.assertRaises(RuntimeError) as error:
            self.make_settings(
                "postgresql+psycopg://user:secret@localhost:5432/"
                f"{EXPECTED_DATABASE_NAME}",
                WRITE_API_TOKEN="short-token",
            )
        self.assertNotIn("short-token", str(error.exception))


if __name__ == "__main__":
    unittest.main()
