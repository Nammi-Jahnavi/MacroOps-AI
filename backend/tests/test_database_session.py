import unittest
from unittest.mock import Mock, patch

from fastapi import HTTPException
from sqlalchemy.exc import OperationalError

from app.db.session import get_db


class DatabaseSessionTests(unittest.TestCase):
    def test_database_errors_are_sanitized_rolled_back_and_closed(self):
        session = Mock()
        connection_error = OperationalError(
            "SELECT 1",
            {},
            RuntimeError("sensitive connection detail"),
        )

        with patch("app.db.session.SessionLocal", return_value=session):
            dependency = get_db()
            self.assertIs(next(dependency), session)
            with self.assertRaises(HTTPException) as error:
                dependency.throw(connection_error)

        self.assertEqual(error.exception.status_code, 503)
        self.assertEqual(
            error.exception.detail,
            "Operational data is temporarily unavailable.",
        )
        self.assertNotIn("sensitive connection detail", str(error.exception))
        session.rollback.assert_called_once()
        session.close.assert_called_once()

    def test_successful_database_dependency_closes_session(self):
        session = Mock()

        with patch("app.db.session.SessionLocal", return_value=session):
            dependency = get_db()
            self.assertIs(next(dependency), session)
            with self.assertRaises(StopIteration):
                next(dependency)

        session.close.assert_called_once()
        session.rollback.assert_not_called()


if __name__ == "__main__":
    unittest.main()
