# Career Skills-Gap Analyzer

A Python pipeline that collects federal job postings from USAJOBS, uses a large language model (LLM) to extract the skills each posting asks for, normalizes the skill names, and produces a gap report for a target role. This is a graduate software engineering capstone project (CS-650).

## How it works

1. **Collect.** `collector.py` searches the USAJOBS API by role, removes duplicates by posting ID, and stores the full posting text in a local SQLite database (`skills.db`, schema in `db.py`).
2. **Extract.** `extract.py` sends each posting to `claude-haiku-5-5` with the prompt in `extraction_prompt_v2.txt`. The reply is structured JSON (skills with a technical or soft type, certifications with a level, education, years of experience). Every reply is checked against a schema before it is saved, and postings already extracted are skipped.
3. **Normalize.** `normalize.py` merges skill variants into one canonical skill using text cleaning, a hand-written alias dictionary, and fuzzy matching with guards against false merges. It writes `normalize_report.txt` listing the result.
4. **Report.** `gap_report.py` takes a target role, optional title filters, and your skills, then ranks skills by how many postings request them and marks each one as "have" or "GAP".

## Results

- 721 postings collected; 435 processed by the LLM with no invalid results.
- 9,162 skill mentions normalized from 4,522 distinct names to 4,410 skills.
- A review of 20 postings (`review.txt`) found no invented skills. The review was LLM-assisted and covered the first 20 postings by ID, so it is not a random sample.
- Example output: `gap_report_it_specialist.txt` and `gap_report_data_scientist.txt`.

## Limitations

- USAJOBS role searches return unrelated postings, so title filters are needed; only 21 postings are data-focused.
- Postings that cover several grades are treated as one posting.
- Federal IT postings name few tools, so Python, SQL, and Git appear rarely for that role.
- Fuzzy matching can occasionally merge names that are close but not equal in meaning.
- The interface is a command line, not a web app. Skill trends over time, question answering, and resume upload are not built.

## Setup

1. Install Python 3 and the dependencies: `pip install -r requirements.txt`
2. Request a USAJOBS API key at https://developer.usajobs.gov/apirequest/
3. Get an Anthropic API key from https://console.anthropic.com/
4. Create a `.env` file in the project folder (it is listed in `.gitignore` and must never be committed):

```
USAJOBS_EMAIL=the-email-you-registered-with
USAJOBS_KEY=your-usajobs-key
ANTHROPIC_API_KEY=your-anthropic-key
```

## Usage

```
python collector.py --roles "data analyst" --max-pages 1   # quick test
python collector.py                                        # all default roles
python extract.py --limit 5                                # try extraction on 5 postings
python extract.py                                          # extract all postings
python normalize.py                                        # build the normalized skills
python gap_report.py --role "data scientist" --title data --skills "python, sql, git" --min-postings 2
python test_collector.py                                   # offline tests
```

The database is created as `skills.db` in the project folder and is not committed.

## Other files

- `extraction_prompt.txt` is the first prompt version, kept for history.
- `archive/` holds early experiments, including the Adzuna test. Adzuna was dropped because it truncates job descriptions to 500 characters.
