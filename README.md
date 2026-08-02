# Sponsor-Verified Analyst Job Matcher

A data pipeline that cross-references live UK job postings against the Home Office's official list of licensed visa sponsors — so you only see roles at companies that can actually sponsor you.

## Why I built this

Job searching as a visa holder comes with an extra layer of friction that most job boards don't account for. LinkedIn, Indeed, and every other platform show you thousands of roles, but they don't tell you which of those companies are even legally able to sponsor a Skilled Worker visa. That means hours spent reading job descriptions, researching individual companies, and applying — only to find out later that the employer doesn't sponsor at all.

This project automates that filtering step. It pulls live job postings directly from job portals, cross-references each employer against the UK Government's public Register of Licensed Sponsors, and returns only the roles where an offer could realistically lead to a visa. The goal is to remove the guesswork and wasted effort from an already stressful process — for myself, and for anyone else in the same position.

## What it does

1. **Downloads** the official UK Home Office Register of Licensed Sponsors (updated daily, publicly available on GOV.UK)
2. **Filters** the register to A-rated Skilled Worker sponsors
3. **Scrapes** live job postings across a configurable list of analyst job titles and locations
4. **Filters out** expired or stale postings
5. **Filters by required skills** mentioned in each job description (Power BI, Excel, Python, SQL, databases, cloud platforms, BI tools)
6. **Fuzzy-matches** company names between job postings and the sponsor register — since legal entity names on the government register (e.g. "HSBC Bank Plc") often differ from how companies list themselves on job boards (e.g. "HSBC")
7. **Outputs** a single clean CSV of live, skill-relevant, sponsor-confirmed roles

## Tech stack & skills demonstrated

| Category | Tools / Techniques |
|---|---|
| **Language** | Python 3 |
| **Data processing** | pandas |
| **Web scraping / data collection** | Apify (Indeed Jobs Scraper actor), REST API integration |
| **Data matching** | Fuzzy string matching (RapidFuzz), text normalization, regex-based entity cleaning |
| **Data engineering patterns** | Multi-source ETL pipeline, data reconciliation across inconsistent naming conventions, multi-condition business rule filtering |
| **Text analysis** | Keyword/skill extraction from unstructured job description text using regex |
| **External data sources** | UK Government open data (Home Office Register of Licensed Sponsors), live job board data |

This project follows the same pattern used in enterprise data matching problems — reconciling two messy, independently-maintained datasets where entity names don't align cleanly. It's the same underlying skill used in CRM deduplication, vendor compliance checks, and customer record matching across systems.

## Setup

```bash
pip install pandas requests apify-client rapidfuzz
```

You'll need:
- A free [Apify](https://apify.com) account and API token
- The current CSV download link from the [GOV.UK Register of Licensed Sponsors](https://www.gov.uk/government/publications/register-of-licensed-sponsors-workers) page (the file is republished daily under a new URL)

Add both to the config section at the top of `sponsored_job_finder.py`, then run:

```bash
python3 sponsored_job_finder.py
```

## Configuration

All key parameters are adjustable at the top of the script:

- `JOB_TITLES` — list of job titles to search (defaults to a broad set of analyst roles)
- `LOCATIONS` — cities/regions to search
- `MIN_SKILL_MATCHES` — how many distinct skill groups a posting must mention to be included
- `SKILL_GROUPS` — the skill keywords being matched (fully customizable)
- `FUZZY_MATCH_THRESHOLD` — how strict the company name matching should be
- `MAX_POSTING_AGE_DAYS` — safety-net cutoff for stale postings

## Limitations & honest caveats

- A sponsor licence means a company **can** sponsor — it doesn't mean they're currently hiring for a sponsored role, or that they'd sponsor a specific candidate.
- Fuzzy name matching isn't perfect. Some genuine matches may be missed if a company's job-board name and registered legal name differ significantly; conversely, some low-confidence matches may be false positives. Treat the match score as a signal, not a guarantee.
- This tool is intended for personal job-search use. Please review the terms of service of any job board before scraping at scale.

## License

MIT — free to use, adapt, and build on.

---

If this helped you in your own job search, I'd love to hear about it. Feel free to open an issue or fork it for your own use case.
