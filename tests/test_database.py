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

    def _raw(self, status_name="IDLE", closed=False, broken=False):
        import psycopg

        raw = Mock(closed=closed, broken=broken)
        raw.info.transaction_status = getattr(psycopg.pq.TransactionStatus, status_name)
        return raw

    def test_ensure_ready_ends_leftover_read_transaction(self):
        raw = self._raw("INTRANS")
        self.assertTrue(PostgresConnection(raw).ensure_ready())
        raw.execute.assert_called_once_with("SELECT 1")
        self.assertEqual(raw.rollback.call_count, 2)

    def test_ensure_ready_rejects_closed_or_broken_connection(self):
        self.assertFalse(PostgresConnection(self._raw(closed=True)).ensure_ready())
        self.assertFalse(PostgresConnection(self._raw(broken=True)).ensure_ready())

    def test_ensure_ready_rejects_connection_the_server_dropped(self):
        import psycopg

        raw = self._raw()
        raw.execute.side_effect = psycopg.OperationalError("server closed the connection unexpectedly")
        self.assertFalse(PostgresConnection(raw).ensure_ready())
        raw.close.assert_called_once_with()


if __name__ == "__main__":
    unittest.main()
