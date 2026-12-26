import unittest
import os
import sys
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from monitor import MonitorService, sort_processes


class FakeCursor:
    def __init__(self, snapshot):
        self.snapshot = snapshot
        self.query = ""

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def execute(self, query):
        self.query = query

    def fetchone(self):
        if "Innodb_data_written" in self.query:
            return ("Innodb_data_written", self.snapshot["written_bytes"])
        if "Threads_connected" in self.query:
            return ("Threads_connected", self.snapshot["connections"])
        return None

    def fetchall(self):
        return self.snapshot["rows"]


class FakeConnection:
    def __init__(self, snapshot):
        self.snapshot = snapshot
        self.closed = False

    def cursor(self):
        return FakeCursor(self.snapshot)

    def close(self):
        self.closed = True


def process(process_id, host="10.0.0.1"):
    return (
        process_id,
        "hos",
        host,
        "hos",
        "Query",
        31,
        "SELECT 1",
        "Test User",
        "Test PC",
    )


def snapshot(written_bytes, connections, rows):
    return {
        "written_bytes": written_bytes,
        "connections": connections,
        "rows": rows,
    }


class MonitorServiceTests(unittest.TestCase):
    def test_process_ids_sort_numerically(self):
        rows = [{"ID": "10"}, {"ID": "2"}, {"ID": "1"}]
        self.assertEqual(
            [row["ID"] for row in sort_processes(rows, "ID")],
            ["1", "2", "10"],
        )

    def test_disk_and_query_alerts_respect_threshold_and_process_lifetime(self):
        mb = 1024 * 1024
        snapshots = [
            snapshot(0, 4, [process(7)]),
            snapshot(6 * mb, 5, [process(7)]),
            snapshot(12 * mb, 5, []),
            snapshot(12 * mb, 5, [process(7)]),
        ]
        connections = [FakeConnection(item) for item in snapshots]
        service = MonitorService()
        settings = {"host": "db", "dbname": "hos", "port": "3306"}

        with (
            patch(
                "monitor.pymysql.connect",
                side_effect=connections,
            ),
            patch("monitor.time.time", side_effect=[100, 101, 102, 103]),
        ):
            first_rows, first_metrics, first_alerts = service.refresh(
                settings, []
            )
            _, second_metrics, second_alerts = service.refresh(settings, [])
            _, _, third_alerts = service.refresh(settings, [])
            _, _, fourth_alerts = service.refresh(settings, [])

        self.assertEqual(first_rows[0]["ID"], 7)
        self.assertEqual(first_metrics["active_queries"], 1)
        self.assertEqual(first_metrics["connections"], 4)
        self.assertEqual(len(first_alerts), 1)
        self.assertIn("Process ID: `7`", first_alerts[0])
        self.assertEqual(second_metrics["write_rate"], 6)
        self.assertEqual(len(second_alerts), 1)
        self.assertIn("Disk Write", second_alerts[0])
        self.assertEqual(len(third_alerts), 1)
        self.assertIn("Disk Write", third_alerts[0])
        self.assertEqual(len(fourth_alerts), 1)
        self.assertIn("Process ID: `7`", fourth_alerts[0])
        self.assertTrue(all(connection.closed for connection in connections))

    def test_ignored_ip_suppresses_query_alert(self):
        service = MonitorService()
        connection = FakeConnection(
            snapshot(0, 1, [process(9, "192.168.1.20:3306")])
        )
        with patch("monitor.pymysql.connect", return_value=connection):
            _, _, alerts = service.refresh(
                {"host": "db", "dbname": "hos", "port": "3306"},
                ["192.168.1.20"],
            )
        self.assertEqual(alerts, [])


if __name__ == "__main__":
    unittest.main()
