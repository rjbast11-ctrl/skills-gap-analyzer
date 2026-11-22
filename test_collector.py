"""Offline tests for the collector. They use fake API responses, so no key is needed.

Run with:  python test_collector.py
"""
import unittest
from unittest.mock import MagicMock, patch

import collector
from db import connect


def make_item(posting_id, title="Data Analyst", duties=None, hiring=None):
    return {
        "MatchedObjectId": posting_id,
        "MatchedObjectDescriptor": {
            "PositionID": "ABC-" + posting_id,
            "PositionTitle": title,
            "OrganizationName": "Example Office",
            "DepartmentName": "Example Department",
            "PositionURI": "https://www.usajobs.gov/job/" + posting_id,
            "PublicationStartDate": "2026-11-10",
            "ApplicationCloseDate": "2026-12-10",
            "PositionLocationDisplay": "Washington, DC",
            "JobGrade": [{"Code": "GS"}],
            "QualificationSummary": "Experience with SQL and Python.",
            "UserArea": {
                "Details": {
                    "LowGrade": "12",
                    "HighGrade": "13",
                    "JobSummary": "Summary text.",
                    "MajorDuties": duties if duties is not None else ["Build dashboards.", "Clean data."],
                    "HiringPath": hiring if hiring is not None else ["public"],
                }
            },
        },
    }


def make_response(items, total):
    resp = MagicMock()
    resp.status_code = 200
    resp.json.return_value = {
        "SearchResult": {"SearchResultItems": items, "SearchResultCountAll": total}
    }
    return resp


class ParseTests(unittest.TestCase):
    def test_parse_basic_fields(self):
        rec = collector.parse_item(make_item("100"))
        self.assertEqual(rec["posting_id"], "100")
        self.assertEqual(rec["title"], "Data Analyst")
        self.assertEqual(rec["pay_plan"], "GS")
        self.assertEqual(rec["open_to_public"], 1)
        self.assertIn("SQL", rec["text_for_extraction"])
        self.assertIn("Build dashboards.", rec["text_for_extraction"])
        self.assertEqual(rec["text_length"], len(rec["text_for_extraction"]))

    def test_employee_only_posting_is_flagged(self):
        rec = collector.parse_item(make_item("101", hiring=["fed-transition"]))
        self.assertEqual(rec["open_to_public"], 0)

    def test_missing_hiring_path_is_unknown(self):
        item = make_item("102")
        del item["MatchedObjectDescriptor"]["UserArea"]["Details"]["HiringPath"]
        self.assertIsNone(collector.parse_item(item)["open_to_public"])

    def test_item_without_id_is_skipped(self):
        item = {"MatchedObjectDescriptor": {"PositionTitle": "No ID"}}
        self.assertIsNone(collector.parse_item(item))

    def test_sparse_item_does_not_crash(self):
        rec = collector.parse_item({"MatchedObjectId": "103", "MatchedObjectDescriptor": {}})
        self.assertEqual(rec["posting_id"], "103")
        self.assertEqual(rec["text_length"], 0)


class StorageTests(unittest.TestCase):
    def setUp(self):
        self.conn = connect(":memory:")

    def test_duplicates_are_not_inserted_twice(self):
        rec = collector.parse_item(make_item("200"))
        self.assertTrue(collector.store_posting(self.conn, rec, "data analyst", "t1"))
        self.assertFalse(collector.store_posting(self.conn, rec, "data analyst", "t2"))
        row = self.conn.execute("SELECT first_seen, last_seen FROM postings").fetchone()
        self.assertEqual((row["first_seen"], row["last_seen"]), ("t1", "t2"))
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM postings").fetchone()[0], 1)

    def test_same_posting_can_match_two_roles(self):
        rec = collector.parse_item(make_item("201"))
        collector.store_posting(self.conn, rec, "data analyst", "t1")
        collector.store_posting(self.conn, rec, "data scientist", "t1")
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM postings").fetchone()[0], 1)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM posting_roles").fetchone()[0], 2)


class CollectTests(unittest.TestCase):
    def setUp(self):
        self.conn = connect(":memory:")

    @patch("collector.time.sleep")
    @patch("collector.requests.get")
    def test_pagination_collects_every_page(self, mock_get, _sleep):
        mock_get.side_effect = [
            make_response([make_item("1"), make_item("2")], total=3),
            make_response([make_item("3")], total=3),
        ]
        fetched, new = collector.collect_role(self.conn, {}, "data analyst", 2, 5, None)
        self.assertEqual((fetched, new), (3, 3))
        self.assertEqual(mock_get.call_count, 2)

    @patch("collector.time.sleep")
    @patch("collector.requests.get")
    def test_second_run_finds_nothing_new(self, mock_get, _sleep):
        mock_get.return_value = make_response([make_item("1"), make_item("2")], total=2)
        collector.collect_role(self.conn, {}, "data analyst", 100, 5, None)
        fetched, new = collector.collect_role(self.conn, {}, "data analyst", 100, 5, None)
        self.assertEqual((fetched, new), (2, 0))
        runs = self.conn.execute("SELECT COUNT(*) FROM collection_runs").fetchone()[0]
        self.assertEqual(runs, 2)

    @patch("collector.time.sleep")
    @patch("collector.requests.get")
    def test_max_pages_limits_requests(self, mock_get, _sleep):
        mock_get.return_value = make_response([make_item("1"), make_item("2")], total=1000)
        collector.collect_role(self.conn, {}, "data analyst", 2, 3, None)
        self.assertEqual(mock_get.call_count, 3)

    @patch("collector.requests.get")
    def test_bad_credentials_stop_the_run(self, mock_get):
        mock_get.return_value = MagicMock(status_code=401)
        with self.assertRaises(SystemExit):
            collector.fetch_page({}, "data analyst", 1, 100, None)


if __name__ == "__main__":
    unittest.main()
