"""Gap report: which skills a target role asks for that you do not list yet.

Examples (project folder, venv active):
    python gap_report.py --role "data analyst" --skills "sql, excel, python"
    python gap_report.py --role "data analyst" --title analyst --title data --skills-file my_skills.txt
    python gap_report.py --role "IT specialist" --type technical --top 30

Skills are ranked by how many postings in the chosen role ask for them. The four
OPM competencies that every IT posting repeats are left out unless you ask for them.
"""
import argparse
import difflib

from db import connect
from normalize import ALIASES, BOILERPLATE, clean


def resolve(conn, text, canonical):
    """Map one typed skill to canonical skill names. Returns (names, matched)."""
    c = clean(text)
    target = ALIASES.get(c, c)
    names = target if isinstance(target, list) else [target]
    found = []
    for name in names:
        if name in canonical:
            found.append(name)
            continue
        row = conn.execute(
            "SELECT s.canonical_name FROM skill_aliases a JOIN skills s USING (skill_id) WHERE a.alias = ?",
            (name,)).fetchone()
        if row:
            found.append(row[0])
            continue
        close = difflib.get_close_matches(name, canonical, n=1, cutoff=0.88)
        if close:
            found.append(close[0])
    return found


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--role", required=True, help='role to analyze, e.g. "data analyst"')
    ap.add_argument("--title", action="append", default=[],
                    help="keep only postings whose title contains this word (repeat for several)")
    ap.add_argument("--skills", default="", help="your skills, separated by commas")
    ap.add_argument("--skills-file", default=None, help="a text file with one skill per line")
    ap.add_argument("--type", choices=["technical", "soft", "all"], default="technical")
    ap.add_argument("--top", type=int, default=25, help="how many in-demand skills to show")
    ap.add_argument("--min-postings", type=int, default=3, help="ignore skills asked for by fewer postings")
    ap.add_argument("--include-boilerplate", action="store_true")
    ap.add_argument("--db", default="skills.db")
    args = ap.parse_args()

    conn = connect(args.db)
    where = "p.posting_id IN (SELECT posting_id FROM posting_roles WHERE role = ?) " \
            "AND p.posting_id IN (SELECT posting_id FROM extractions WHERE status = 'ok')"
    params = [args.role]
    if args.title:
        where += " AND (" + " OR ".join("LOWER(p.title) LIKE ?" for _ in args.title) + ")"
        params += [f"%{t.lower()}%" for t in args.title]
    total = conn.execute(f"SELECT COUNT(*) FROM postings p WHERE {where}", params).fetchone()[0]
    if total == 0:
        print("No extracted postings match that role and title filter.")
        return

    typed = [s.strip() for s in args.skills.split(",") if s.strip()]
    if args.skills_file:
        typed += [l.strip() for l in open(args.skills_file, encoding="utf-8") if l.strip()]
    canonical = [r[0] for r in conn.execute("SELECT canonical_name FROM skills")]
    have, unknown = set(), []
    for text in typed:
        names = resolve(conn, text, canonical)
        if names:
            have.update(names)
        else:
            unknown.append(text)

    sql = f"""SELECT s.canonical_name, s.skill_type, COUNT(DISTINCT ps.posting_id) AS n,
                     SUM(ps.level = 'required') AS req
              FROM posting_skills ps JOIN skills s USING (skill_id) JOIN postings p USING (posting_id)
              WHERE {where} AND s.skill_type != 'certification'
              GROUP BY s.skill_id HAVING n >= ? ORDER BY n DESC, s.canonical_name"""
    rows = conn.execute(sql, params + [args.min_postings]).fetchall()
    if args.type != "all":
        rows = [r for r in rows if r["skill_type"] == args.type]
    if not args.include_boilerplate:
        rows = [r for r in rows if r["canonical_name"] not in BOILERPLATE]
    rows = rows[: args.top]

    lines = []
    out = lines.append
    title_note = f", title contains {' or '.join(args.title)}" if args.title else ""
    out(f"SKILLS GAP REPORT  role: {args.role}{title_note}")
    out(f"Postings analyzed: {total}   Skill type: {args.type}   Minimum postings per skill: {args.min_postings}")
    if typed:
        out(f"Your skills recognized: {len(have)} of {len(typed)} typed")
        if unknown:
            out(f"Not recognized (not asked for in this role, or spelled differently): {', '.join(unknown)}")
    out("")
    out(f"{'#':>3}  {'Skill':<38} {'Postings':>8} {'Share':>6} {'Required':>9}  Status")
    out("-" * 78)
    covered = demand = 0
    for i, r in enumerate(rows, 1):
        status = ""
        if typed:
            status = "have" if r["canonical_name"] in have else "GAP"
        demand += r["n"]
        covered += r["n"] if r["canonical_name"] in have else 0
        out(f"{i:>3}  {r['canonical_name']:<38} {r['n']:>8} {r['n'] / total:>6.0%} {r['req']:>9}  {status}")
    if typed and demand:
        out("")
        out(f"Coverage of the top {len(rows)} skills, weighted by demand: {covered / demand:.0%}")
        gaps = [r["canonical_name"] for r in rows if r["canonical_name"] not in have][:5]
        if gaps:
            out("Biggest gaps to close first: " + ", ".join(gaps))
    if have:
        out("")
        out("Your skills in this role (all postings analyzed, any level):")
        counts = conn.execute(
            f"""SELECT s.canonical_name, COUNT(DISTINCT ps.posting_id) AS n
                FROM posting_skills ps JOIN skills s USING (skill_id) JOIN postings p USING (posting_id)
                WHERE {where} GROUP BY s.skill_id""", params).fetchall()
        by_name = {r["canonical_name"]: r["n"] for r in counts}
        for name in sorted(have, key=lambda n: -by_name.get(n, 0)):
            n = by_name.get(name, 0)
            out(f"    {name:<38} {n:>4} postings ({n / total:.0%})")
    text = "\n".join(lines)
    print(text)
    fname = "gap_report_" + args.role.lower().replace(" ", "_") + ".txt"
    with open(fname, "w", encoding="utf-8") as f:
        f.write(text + "\n")
    print(f"\nSaved to {fname}")


if __name__ == "__main__":
    main()
