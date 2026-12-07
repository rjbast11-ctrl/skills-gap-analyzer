"""Normalize extracted skills into the skills, skill_aliases and posting_skills tables.

Steps: clean each name, apply the hand-made alias dictionary, merge near-identical
spellings with fuzzy matching, then write the tables. Safe to rerun: it rebuilds
the three tables from the extractions each time.

Usage (project folder, venv active):  python normalize.py
Writes normalize_report.txt so you can review every merge it made.
"""
import difflib
import json
import re
from collections import Counter, defaultdict

from db import connect

# The four OPM competencies that every 2210 IT posting repeats. The gap report
# leaves these out of its main ranking.
BOILERPLATE = {"attention to detail", "customer service", "oral communication", "problem solving"}

FUZZY_THRESHOLD = 0.94   # similarity needed to merge two spellings
FUZZY_MIN_LENGTH = 8     # short names such as "r" or "sql" are never fuzzy matched
# Pairs of words that look alike to the matcher but mean opposite things.
OPPOSITES = [("qualitative", "quantitative"), ("internal", "external"),
             ("hardware", "software"), ("inbound", "outbound")]

# Hand-made aliases, written against the cleaned form of a name (lowercase,
# hyphens as spaces, "microsoft " removed). A list maps one name to several skills.
ALIASES = {
    "sdlc": "software development life cycle",
    "software development lifecycle": "software development life cycle",
    "agile development": "agile", "agile methodologies": "agile", "agile methodology": "agile",
    "agile/scrum": "agile", "scaled agile practices": "agile", "scaled agile": "agile",
    "agile project management": "agile", "agile environment": "agile", "agile practices": "agile",
    "disciplined agile development": "agile",
    "ci/cd pipelines": "ci/cd", "ci/cd pipeline": "ci/cd", "cicd": "ci/cd",
    "mssql": "sql server", "ms sql server": "sql server",
    "advanced sql": "sql", "sql queries": "sql", "sql programming": "sql",
    "ms excel": "excel",
    "oral and written communication": ["oral communication", "written communication"],
    "written and oral communication": ["oral communication", "written communication"],
    "written and verbal communication": ["oral communication", "written communication"],
    "verbal and written communication": ["oral communication", "written communication"],
    "verbal communication": "oral communication",
    "communication skills": "communication",
    "cost/benefit analysis": "cost benefit analysis",
    "stakeholder collaboration": "stakeholder engagement",
    "stakeholder coordination": "stakeholder engagement",
    "data analytics": "data analysis",
    "report development": "report preparation",
    "report writing": "report preparation",
}


def clean(name):
    name = name.strip().lower().replace("&", " and ")
    name = re.sub(r"[-_]", " ", name)
    name = re.sub(r"^microsoft ", "", name)
    return re.sub(r"\s+", " ", name).strip()


def canonical_names(raw, counts):
    """Return the list of canonical names for one raw skill name."""
    c = clean(raw)
    target = ALIASES.get(c, c)
    return target if isinstance(target, list) else [target]


def fuzzy_merges(counts):
    """Map less common spellings to a near-identical, more common one."""
    names = sorted((n for n in counts if len(n) >= FUZZY_MIN_LENGTH), key=lambda n: -counts[n])
    merged = {}
    kept = []
    for name in names:
        match = None
        for other in kept:
            if re.findall(r"\d+", name) != re.findall(r"\d+", other):
                continue
            if abs(len(name) - len(other)) > 3:
                continue
            if any((a in name and b in other) or (b in name and a in other) for a, b in OPPOSITES):
                continue
            if difflib.SequenceMatcher(None, name, other).ratio() >= FUZZY_THRESHOLD:
                match = other
                break
        if match:
            merged[name] = match
        else:
            kept.append(name)
    return merged


def main():
    conn = connect("skills.db")
    rows = conn.execute("SELECT posting_id, result_json FROM extractions WHERE status = 'ok'").fetchall()

    mentions = []   # (posting_id, raw name, level, type)
    for row in rows:
        data = json.loads(row["result_json"])
        for key, level in (("required_skills", "required"), ("preferred_skills", "preferred")):
            for s in data[key]:
                mentions.append((row["posting_id"], s["name"], level, s["type"]))
        for cert in data["certifications"]:
            mentions.append((row["posting_id"], cert["name"], cert["level"], "certification"))

    # Pass 1: clean and alias.
    first = [(pid, raw, lvl, typ, canonical_names(raw, None)) for pid, raw, lvl, typ in mentions]
    counts = Counter(n for *_, names in first for n in names)
    # Pass 2: fuzzy merge.
    fuzzy = fuzzy_merges(counts)
    final = []
    for pid, raw, lvl, typ, names in first:
        final.append((pid, raw, lvl, typ, [fuzzy.get(n, n) for n in names]))

    type_votes = defaultdict(Counter)
    for _, _, _, typ, names in final:
        for n in names:
            type_votes[n][typ] += 1

    def skill_type(name):
        votes = type_votes[name]
        if votes["certification"]:
            return "certification"
        return "soft" if votes["soft"] > votes["technical"] else "technical"

    conn.execute("DELETE FROM posting_skills")
    conn.execute("DELETE FROM skill_aliases")
    conn.execute("DELETE FROM skills")
    ids = {}
    for name in sorted(type_votes):
        cur = conn.execute("INSERT INTO skills (canonical_name, skill_type) VALUES (?, ?)", (name, skill_type(name)))
        ids[name] = cur.lastrowid

    per_posting = {}
    aliases = {}
    for pid, raw, lvl, typ, names in final:
        for n in names:
            sid = ids[n]
            aliases.setdefault(clean(raw), sid)
            key = (pid, sid)
            if key not in per_posting or lvl == "required":
                per_posting[key] = (lvl, raw)
    for alias, sid in aliases.items():
        conn.execute("INSERT OR IGNORE INTO skill_aliases (alias, skill_id) VALUES (?, ?)", (alias, sid))
    for (pid, sid), (lvl, raw) in per_posting.items():
        conn.execute("INSERT OR IGNORE INTO posting_skills (posting_id, skill_id, level, raw_phrase) VALUES (?, ?, ?, ?)",
                     (pid, sid, lvl, raw))
    conn.commit()

    with open("normalize_report.txt", "w", encoding="utf-8") as f:
        f.write("FUZZY MERGES (spelling -> kept name)\n")
        for a, b in sorted(fuzzy.items()):
            f.write(f"{a} -> {b}\n")
        f.write("\nHAND ALIASES USED\n")
        used = {clean(raw) for _, raw, *_ in final}
        for a, b in ALIASES.items():
            if a in used:
                f.write(f"{a} -> {b}\n")

    raw_names = {clean(m[1]) for m in mentions}
    print(f"{len(rows)} postings, {len(mentions)} mentions")
    print(f"{len(raw_names)} distinct names after cleaning, {len(ids)} skills after merging")
    print(f"{len(fuzzy)} fuzzy merges, {len(per_posting)} posting-skill links")
    print("Wrote normalize_report.txt")


if __name__ == "__main__":
    main()
