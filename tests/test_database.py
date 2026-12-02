import unittest
from unittest.mock import Mock

from app.db import PostgresConnection


class PostgresConnectionTest(unittest.TestCase):
    def test_translates_sqlite_placeholders_for_psycopg(self):
        raw = Mock()
        connection = PostgresConnection(raw)

        connection.execute(
            "SELECT * FROM articles WHERE id = ? AND url = ?",
            (12, "https://example.test/story"),
        )

        raw.execute.assert_called_once_with(
            "SELECT * FROM articles WHERE id = %s AND url = %s",
            (12, "https://example.test/story"),
        )

    def test_forwards_commit_rollback_and_close(self):
        raw = Mock()
        connection = PostgresConnection(raw)

        connection.commit()
        connection.rollback()
        connection.close()

        raw.commit.assert_called_once_with()
        raw.rollback.assert_called_once_with()
        raw.close.assert_called_once_with()


if __name__ == "__main__":
    unittest.main()
