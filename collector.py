"""Collect USAJOBS postings into a local SQLite database.

Usage examples (run from the project folder):
    python collector.py --roles "data analyst" --max-pages 1     # quick test
    python collector.py                                          # default roles
    python collector.py --days 7                                 # only the last 7 days

Credentials come from .env: USAJOBS_EMAIL and USAJOBS_KEY.
"""
import argparse
import json
import os
import sys
import time
from datetime import datetime, timezone

import requests
from dotenv import load_dotenv

from db import connect

API_URL = "https://data.usajobs.gov/api/search"
DEFAULT_ROLES = ["data analyst", "data scientist", "software developer", "IT specialist"]


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def make_headers():
    email = os.environ.get("USAJOBS_EMAIL")
    key = os.environ.get("USAJOBS_KEY")
    if not email or not key:
        sys.exit("Missing USAJOBS_EMAIL or USAJOBS_KEY in .env")
    return {"Host": "data.usajobs.gov", "User-Agent": email, "Authorization-Key": key}


def fetch_page(headers, role, page, per_page, days):
    """Return the parsed JSON for one page of search results."""
    params = {"Keyword": role, "ResultsPerPage": per_page, "Page": page}
    if days:
        params["DatePosted"] = days
    for attempt in range(3):
        r = requests.get(API_URL, headers=headers, params=params, timeout=30)
        if r.status_code == 200:
            return r.json()
        if r.status_code in (401, 403):
            sys.exit("USAJOBS rejected the credentials (HTTP %d). Check .env." % r.status_code)
        if r.status_code == 429 or r.status_code >= 500:
            time.sleep(5 * (attempt + 1))
            continue
        raise RuntimeError("Unexpected HTTP %d: %s" % (r.status_code, r.text[:200]))
    raise RuntimeError("USAJOBS kept failing after 3 attempts")


def _join(value):
    """Duties arrive as a list; qualifications as a string. Return one string."""
    if isinstance(value, list):
        return "\n".join(str(v) for v in value)
    return value or ""


def parse_item(item):
    """Turn one search result item into a flat record, or None if it has no ID."""
    d = item.get("MatchedObjectDescriptor") or {}
    details = (d.get("UserArea") or {}).get("Details") or {}

    posting_id = str(item.get("MatchedObjectId") or d.get("PositionID") or "")
    if not posting_id:
        return None

    qualification = d.get("QualificationSummary") or ""
    duties = _join(details.get("MajorDuties"))
    text = (qualification.strip() + "\n\n" + duties.strip()).strip()

    grades = d.get("JobGrade") or []
    pay_plan = grades[0].get("Code") if grades and isinstance(grades[0], dict) else None

    hiring = details.get("HiringPath")
    open_to_public = None
    if isinstance(hiring, list) and hiring:
        open_to_public = 1 if any(str(h).lower() == "public" for h in hiring) else 0

    return {
        "posting_id": posting_id,
        "title": d.get("PositionTitle"),
        "organization": d.get("OrganizationName"),
        "department": d.get("DepartmentName"),
        "url": d.get("PositionURI"),
        "pay_plan": pay_plan,
        "low_grade": details.get("LowGrade"),
        "high_grade": details.get("HighGrade"),
        "location": d.get("PositionLocationDisplay"),
        "open_date": d.get("PublicationStartDate"),
        "close_date": d.get("ApplicationCloseDate"),
        "hiring_path": json.dumps(hiring) if hiring is not None else None,
        "open_to_public": open_to_public,
        "qualification_summary": qualification,
        "job_summary": _join(details.get("JobSummary")),
        "major_duties": duties,
        "education": _join(details.get("Education")),
        "requirements": _join(details.get("Requirements")),
        "text_for_extraction": text,
        "text_length": len(text),
        "raw_json": json.dumps(item),
    }


def store_posting(conn, rec, role, timestamp):
    """Insert a new posting or refresh last_seen. Return True if it was new."""
    exists = conn.execute(
        "SELECT 1 FROM postings WHERE posting_id = ?", (rec["posting_id"],)
    ).fetchone()
    if exists is None:
        cols = list(rec.keys()) + ["first_seen", "last_seen"]
        values = dict(rec, first_seen=timestamp, last_seen=timestamp)
        conn.execute(
            "INSERT INTO postings (%s) VALUES (%s)"
            % (", ".join(cols), ", ".join(":" + c for c in cols)),
            values,
        )
    else:
        conn.execute(
            "UPDATE postings SET last_seen = ? WHERE posting_id = ?",
            (timestamp, rec["posting_id"]),
        )
    conn.execute(
        "INSERT OR IGNORE INTO posting_roles (posting_id, role) VALUES (?, ?)",
        (rec["posting_id"], role),
    )
    return exists is None


def collect_role(conn, headers, role, per_page, max_pages, days):
    """Collect every page (up to max_pages) for one search term."""
    timestamp = now()
    fetched = 0
    new = 0
    for page in range(1, max_pages + 1):
        data = fetch_page(headers, role, page, per_page, days)
        result = data.get("SearchResult") or {}
        items = result.get("SearchResultItems") or []
        for item in items:
            rec = parse_item(item)
            if rec is None:
                continue
            fetched += 1
            if store_posting(conn, rec, role, timestamp):
                new += 1
        conn.commit()
        total = int(result.get("SearchResultCountAll") or 0)
        if len(items) < per_page or page * per_page >= total:
            break
        time.sleep(1)
    conn.execute(
        "INSERT INTO collection_runs (started_at, role, fetched, new_postings) VALUES (?, ?, ?, ?)",
        (timestamp, role, fetched, new),
    )
    conn.commit()
    return fetched, new


def main():
    parser = argparse.ArgumentParser(description="Collect USAJOBS postings into SQLite.")
    parser.add_argument("--roles", nargs="+", default=DEFAULT_ROLES, help="search terms")
    parser.add_argument("--max-pages", type=int, default=5, help="pages per role")
    parser.add_argument("--per-page", type=int, default=100, help="results per page (max 500)")
    parser.add_argument("--days", type=int, default=None, help="only postings from the last N days")
    parser.add_argument("--db", default="skills.db", help="database file")
    args = parser.parse_args()

    load_dotenv()
    headers = make_headers()
    conn = connect(args.db)

    for role in args.roles:
        try:
            fetched, new = collect_role(conn, headers, role, args.per_page, args.max_pages, args.days)
            print("%-20s fetched %4d, new %4d" % (role, fetched, new))
        except RuntimeError as err:
            print("%-20s FAILED: %s" % (role, err))
        time.sleep(1)

    total = conn.execute("SELECT COUNT(*) FROM postings").fetchone()[0]
    print("Postings in database: %d" % total)


if __name__ == "__main__":
    main()
