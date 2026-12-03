"""Run LLM skill extraction over stored postings and cache results by posting ID.

Usage (from the project folder, venv active):
    python extract.py --limit 5            # small test batch
    python extract.py                      # everything not yet extracted
    python extract.py --role "data analyst" --limit 100
"""
import argparse
import json
import sys
from datetime import datetime, timezone

import anthropic
from dotenv import load_dotenv

from db import connect

PROMPT_FILE = "extraction_prompt_v2.txt"
DEFAULT_MODEL = "claude-haiku-5-5"
MAX_TEXT_CHARS = 12000
EDUCATION = {"high school", "some college", "associate", "bachelor", "master", "doctorate"}
SKILL_TYPES = {"technical", "soft"}


def parse_json(raw):
    """Pull the JSON object out of the model's reply, tolerating code fences."""
    start, end = raw.find("{"), raw.rfind("}")
    if start == -1 or end == -1:
        raise ValueError("no JSON object found")
    return json.loads(raw[start:end + 1])


def validate(data):
    """Raise ValueError if the extraction does not match the schema."""
    for key in ("required_skills", "preferred_skills"):
        items = data.get(key)
        if not isinstance(items, list):
            raise ValueError(f"{key} must be a list")
        for item in items:
            if not isinstance(item, dict) or not isinstance(item.get("name"), str) or not item["name"].strip():
                raise ValueError(f"bad skill in {key}: {item!r}")
            if item.get("type") not in SKILL_TYPES:
                raise ValueError(f"bad skill type in {key}: {item!r}")
    certs = data.get("certifications")
    if not isinstance(certs, list):
        raise ValueError("certifications must be a list")
    for c in certs:
        if not isinstance(c, dict) or not isinstance(c.get("name"), str) or not c["name"].strip():
            raise ValueError(f"bad certification: {c!r}")
        if c.get("level") not in ("required", "preferred"):
            raise ValueError(f"bad certification level: {c!r}")
    edu = data.get("education")
    if edu is not None and edu not in EDUCATION:
        raise ValueError(f"bad education: {edu!r}")
    yrs = data.get("years_experience")
    if yrs is not None and (isinstance(yrs, bool) or not isinstance(yrs, int)):
        raise ValueError(f"bad years_experience: {yrs!r}")


def extract_one(client, model, instructions, title, text):
    """Return (status, result_json_text, usage)."""
    prompt = f"{instructions}\n\nPosting:\n{title}\n\n{text[:MAX_TEXT_CHARS]}"
    msg = client.messages.create(
        model=model,
        max_tokens=4000,
        messages=[{"role": "user", "content": prompt}],
    )
    raw = "".join(b.text for b in msg.content if b.type == "text")
    try:
        data = parse_json(raw)
        validate(data)
        return "ok", json.dumps(data), msg.usage
    except (ValueError, json.JSONDecodeError):
        return "invalid", raw, msg.usage


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--role", default=None)
    parser.add_argument("--model", default=DEFAULT_MODEL)
    parser.add_argument("--db", default="skills.db")
    args = parser.parse_args()

    load_dotenv()
    client = anthropic.Anthropic()
    instructions = open(PROMPT_FILE, encoding="utf-8").read()
    conn = connect(args.db)

    sql = """
        SELECT p.posting_id, p.title, p.text_for_extraction FROM postings p
        WHERE p.text_for_extraction IS NOT NULL AND p.text_for_extraction != ''
          AND p.posting_id NOT IN (SELECT posting_id FROM extractions WHERE status = 'ok')
    """
    params = []
    if args.role:
        sql += " AND p.posting_id IN (SELECT posting_id FROM posting_roles WHERE role = ?)"
        params.append(args.role)
    sql += " ORDER BY p.posting_id"
    if args.limit:
        sql += " LIMIT ?"
        params.append(args.limit)
    rows = conn.execute(sql, params).fetchall()
    print(f"{len(rows)} postings to extract with {args.model}")

    counts = {"ok": 0, "invalid": 0, "error": 0}
    tokens_in = tokens_out = 0
    for i, row in enumerate(rows, 1):
        try:
            status, result, usage = extract_one(
                client, args.model, instructions, row["title"], row["text_for_extraction"])
        except (anthropic.AuthenticationError, anthropic.PermissionDeniedError) as e:
            print(f"Stopping: {e}")
            sys.exit(1)
        except anthropic.APIError as e:
            counts["error"] += 1
            print(f"[{i}/{len(rows)}] {row['posting_id']}: API error {e}")
            continue
        tokens_in += usage.input_tokens
        tokens_out += usage.output_tokens
        counts[status] += 1
        conn.execute(
            "INSERT OR REPLACE INTO extractions "
            "(posting_id, model, prompt_file, result_json, status, created_at) VALUES (?,?,?,?,?,?)",
            (row["posting_id"], args.model, PROMPT_FILE, result, status,
             datetime.now(timezone.utc).isoformat()),
        )
        conn.commit()
        print(f"[{i}/{len(rows)}] {row['posting_id']} {status}  {row['title'][:50]}")

    print(f"\nDone. ok={counts['ok']} invalid={counts['invalid']} error={counts['error']}")
    print(f"Tokens: {tokens_in} in, {tokens_out} out")


if __name__ == "__main__":
    main()
