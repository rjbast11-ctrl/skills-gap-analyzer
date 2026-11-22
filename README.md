# Career Skills-Gap Analyzer

A Python pipeline that collects public job postings, uses a large language model (LLM) to extract the skills each posting asks for, and produces a gap report for a target role. This is a graduate software engineering capstone project (CS-650).

## How it works

1. **Collect.** `collector.py` pulls postings from the USAJOBS API, removes duplicates by posting ID, and stores them in a local SQLite database.
2. **Extract.** An LLM reads each posting and returns structured JSON (required skills, preferred skills, certifications, education, years of experience). The prompt is in `extraction_prompt.txt`.
3. **Normalize.** Skill variants such as "Python 3" and "python programming" are merged into one canonical skill.
4. **Report.** The user enters a target role and current skills, and the report ranks skills by how many postings request them and marks which ones are missing.

## Status

- Done: USAJOBS and Adzuna API tests, draft extraction prompt, database schema, collector.
- Finding: Adzuna truncates job descriptions to 500 characters, so USAJOBS is the primary data source.
- Next: LLM extraction with validation and caching, normalization, gap report, and the interface.

## Setup

1. Install Python 3 and the dependencies: `pip install -r requirements.txt`
2. Request a USAJOBS API key at https://developer.usajobs.gov/apirequest/
3. Create a `.env` file in the project folder (it is listed in `.gitignore` and must never be committed):

```
USAJOBS_EMAIL=the-email-you-registered-with
USAJOBS_KEY=your-key
```

## Usage

```
python collector.py --roles "data analyst" --max-pages 1   # quick test
python collector.py                                        # all default roles
python test_collector.py                                   # offline tests
```

The database is created as `skills.db` in the project folder and is not committed.
