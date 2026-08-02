"""
Sponsored Data Analyst Job Finder
----------------------------------
End-to-end pipeline:
  1. Downloads & filters the Home Office Sponsor Register (Skilled Worker, A-rated)
  2. Scrapes live job postings from Indeed via Apify for a list of job titles/locations
  3. Matches job postings against sponsor companies (fuzzy match, since legal entity
     names on the register often differ from brand names on job boards)
  4. Outputs a single CSV: real, live roles at companies that can actually sponsor you

Usage:
    pip install pandas requests apify-client rapidfuzz --break-system-packages
    python sponsored_job_finder.py

You'll need:
    - APIFY_API_TOKEN: from https://console.apify.com/account/integrations
    - Today's sponsor register CSV URL (from gov.uk, changes daily)
"""

import re
import os
import pandas as pd
import requests
from io import StringIO
from apify_client import ApifyClient
from rapidfuzz import fuzz

# ============================================================
# CONFIG — edit these before running
# ============================================================
# Your Apify token and the sponsor CSV URL are loaded from environment
# variables (or a local .env file) rather than hardcoded here. This means
# you can safely publish this script on GitHub without ever exposing your
# real credentials — anyone running it just supplies their own token.
#
# To set them locally: create a file called .env in the same folder as
# this script (NEVER commit it — see .gitignore below) containing:
#
#   APIFY_API_TOKEN=your_real_token_here
#   SPONSOR_CSV_URL=https://assets.publishing.service.gov.uk/media/.../file.csv
#
# Then install: pip install python-dotenv
try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass  # dotenv is optional — env vars can also be set directly in the shell

APIFY_API_TOKEN = os.environ.get("APIFY_API_TOKEN", "")
SPONSOR_CSV_URL = os.environ.get("SPONSOR_CSV_URL", "")

JOB_TITLES = [
    "Data Analyst",
    "Insight Analyst",
    "Commercial Analyst",
    "MI Analyst",
    "Business Analyst",
    "Reporting Analyst",
    "Customer Insight Analyst",
    "Marketing Analyst",
    "Operations Analyst",
    "Analyst",  # broad catch-all — the skills filter below does the real narrowing
]

LOCATIONS = ["Birmingham", "London"]   # add more towns as you like
DATE_POSTED = "7"                       # "1", "3", "7", or "14" days
RESULTS_PER_SEARCH = 50
FUZZY_MATCH_THRESHOLD = 85              # 0-100, higher = stricter match

# A job is kept if its description mentions at least this many distinct
# skill groups below. Raise to 3-4 for a tighter, more relevant list;
# lower to 1-2 to cast a wider net.
MIN_SKILL_MATCHES = 2

# Drop postings older than this many days as a staleness safety-net
# (used even when no explicit deadline field exists, since old untouched
# Indeed listings are usually dead leads).
MAX_POSTING_AGE_DAYS = 14

SKILL_GROUPS = {
    "power_bi":  [r"power\s*bi"],
    "excel":     [r"excel"],
    "python":    [r"\bpython\b", r"\bpandas\b"],
    "sql":       [r"\bsql\b", r"mysql", r"postgres", r"t-sql", r"pl/sql"],
    "database":  [r"database", r"data warehouse", r"data\s*base", r"etl"],
    "cloud":     [r"\baws\b", r"azure", r"\bgcp\b", r"snowflake", r"cloud"],
    "bi_tools":  [r"tableau", r"looker", r"qlik"],
}

WEST_MIDLANDS_TOWNS = [
    "birmingham", "coventry", "wolverhampton", "solihull", "dudley",
    "walsall", "west bromwich", "sandwell", "bromsgrove", "redditch",
    "worcester", "stourbridge", "sutton coldfield", "kidderminster",
    "halesowen", "smethwick", "tamworth", "nuneaton", "rugby",
    "leamington spa", "warwick", "stratford-upon-avon", "telford",
    "shrewsbury", "wednesbury", "oldbury", "brierley hill",
]

# ============================================================
# Step 1: Load & filter sponsor register
# ============================================================
def load_sponsors(csv_url: str) -> pd.DataFrame:
    print("Downloading sponsor register...")
    resp = requests.get(csv_url, timeout=60)
    resp.raise_for_status()
    df = pd.read_csv(StringIO(resp.text))
    df.columns = [c.strip() for c in df.columns]
    return df

def filter_sponsors(df: pd.DataFrame, restrict_to_west_midlands: bool = False) -> pd.DataFrame:
    name_col = df.columns[0]
    town_col = next(c for c in df.columns if "town" in c.lower() or "city" in c.lower())
    rating_col = next(c for c in df.columns if "rating" in c.lower())
    route_col = next(c for c in df.columns if "route" in c.lower())

    skilled_worker_mask = df[route_col].astype(str).str.contains("Skilled Worker", case=False, na=False)
    a_rating_mask = df[rating_col].astype(str).str.contains("A rating", case=False, na=False)
    mask = skilled_worker_mask & a_rating_mask

    if restrict_to_west_midlands:
        town_mask = df[town_col].astype(str).str.lower().str.strip().isin(WEST_MIDLANDS_TOWNS)
        mask &= town_mask

    result = df[mask].copy()
    result["_clean_name"] = result[name_col].apply(clean_company_name)
    return result

def clean_company_name(name: str) -> str:
    """Normalize company names for matching (strip Ltd/Limited/PLC/etc)."""
    name = str(name).lower()
    name = re.sub(r"\b(ltd|limited|plc|llp|group|holdings|uk|the)\b", "", name)
    name = re.sub(r"[^a-z0-9\s]", "", name)
    return re.sub(r"\s+", " ", name).strip()

# ============================================================
# Step 2: Scrape live jobs from Indeed via Apify
# ============================================================
def scrape_jobs(client: ApifyClient) -> pd.DataFrame:
    all_jobs = []
    for title in JOB_TITLES:
        for location in LOCATIONS:
            print(f"Searching: '{title}' in '{location}'...")
            run_input = {
                "country": "uk",
                "title": title,
                "location": location,
                "limit": RESULTS_PER_SEARCH,
                "datePosted": DATE_POSTED,
            }
            run = client.actor("valig/indeed-jobs-scraper").call(run_input=run_input)
            items = list(client.dataset(run["defaultDatasetId"]).iterate_items())
            for item in items:
                item["_search_title"] = title
                item["_search_location"] = location
            all_jobs.extend(items)

    jobs_df = pd.DataFrame(all_jobs)
    if jobs_df.empty:
        return jobs_df

    # This scraper returns company info under 'employer' (often a nested
    # object with a 'name' key), not a flat 'company' field.
    company_field = next(
        (c for c in jobs_df.columns if c.lower() in ("company", "companyname", "company_name", "employer")),
        None,
    )
    if company_field is None:
        raise ValueError(f"Couldn't find a company name field. Columns: {list(jobs_df.columns)}")

    def extract_company_name(value):
        if isinstance(value, dict):
            return value.get("name", "")
        return value

    jobs_df["_company_name"] = jobs_df[company_field].apply(extract_company_name)
    jobs_df["_clean_company"] = jobs_df["_company_name"].apply(clean_company_name)
    jobs_df.drop_duplicates(subset=["_company_name", "title"] if "title" in jobs_df.columns else ["_company_name"], inplace=True)
    return jobs_df

# ============================================================
# Step 2b: Filter jobs by required skills mentioned in the description
# ============================================================
def count_skill_matches(text: str) -> tuple:
    """Returns (number of distinct skill groups found, list of group names found)."""
    if not isinstance(text, str):
        return 0, []
    text_lower = text.lower()
    found_groups = []
    for group_name, patterns in SKILL_GROUPS.items():
        if any(re.search(pattern, text_lower) for pattern in patterns):
            found_groups.append(group_name)
    return len(found_groups), found_groups

def filter_by_skills(jobs_df: pd.DataFrame) -> pd.DataFrame:
    # Try common field names for the job description; adjust if the actor's
    # output uses a different key (check jobs_df.columns if this errors).
    desc_field = next(
        (c for c in jobs_df.columns if c.lower() in ("description", "jobdescription", "job_description", "snippet")),
        None,
    )
    if desc_field is None:
        raise ValueError(f"Couldn't find a description field. Columns: {list(jobs_df.columns)}")

    def extract_description_text(value):
        if isinstance(value, dict):
            return value.get("text", "")
        return value

    results = jobs_df[desc_field].apply(extract_description_text).apply(count_skill_matches)
    jobs_df["_skill_match_count"] = results.apply(lambda r: r[0])
    jobs_df["_skills_found"] = results.apply(lambda r: ", ".join(r[1]))

    return jobs_df[jobs_df["_skill_match_count"] >= MIN_SKILL_MATCHES].copy()

# ============================================================
# Step 2c: Drop expired / stale postings
# ============================================================
def filter_by_date(jobs_df: pd.DataFrame) -> pd.DataFrame:
    import datetime

    today = pd.Timestamp(datetime.date.today())

    # This scraper returns an explicit boolean 'expired' field plus an
    # 'expirationDate' — use these directly instead of guessing.
    if "expired" in jobs_df.columns:
        before = len(jobs_df)
        jobs_df = jobs_df[jobs_df["expired"] != True].copy()  # noqa: E712
        dropped = before - len(jobs_df)
        if dropped:
            print(f"Dropped {dropped} posting(s) marked expired=True.")
    elif any("expir" in c.lower() for c in jobs_df.columns):
        deadline_field = next(c for c in jobs_df.columns if "expir" in c.lower() and "date" in c.lower())
        parsed = pd.to_datetime(jobs_df[deadline_field], errors="coerce", utc=True).dt.tz_localize(None)
        keep_mask = parsed.isna() | (parsed >= today)
        dropped = (~keep_mask).sum()
        if dropped:
            print(f"Dropped {dropped} posting(s) past their listed deadline ('{deadline_field}').")
        jobs_df = jobs_df[keep_mask].copy()
    else:
        print("No explicit deadline field found in scraper output — "
              "Indeed rarely publishes one. Falling back to posting-age filter only.")

    # Staleness safety-net based on posting date (datePublished/dateOnIndeed
    # for this scraper), regardless of the above.
    posted_field = next(
        (c for c in jobs_df.columns
         if c.lower() in ("posteddate", "posted_date", "dateposted", "date_posted",
                           "postedat", "posted_at", "datepublished", "dateonindeed")),
        None,
    )
    if posted_field:
        posted_parsed = pd.to_datetime(jobs_df[posted_field], errors="coerce", utc=True).dt.tz_localize(None)
        age_days = (today - posted_parsed).dt.days
        keep_mask = age_days.isna() | (age_days <= MAX_POSTING_AGE_DAYS)
        dropped = (~keep_mask).sum()
        if dropped:
            print(f"Dropped {dropped} posting(s) older than {MAX_POSTING_AGE_DAYS} days ('{posted_field}').")
        jobs_df = jobs_df[keep_mask].copy()
    else:
        print("No posting-date field found — skipping staleness filter "
              "(check jobs_df.columns if you want to add this).")

    return jobs_df

# ============================================================
# Step 3: Fuzzy match jobs to sponsors
# ============================================================
def match_jobs_to_sponsors(jobs_df: pd.DataFrame, sponsors_df: pd.DataFrame) -> pd.DataFrame:
    sponsor_names = sponsors_df["_clean_name"].tolist()
    matches = []

    for _, job in jobs_df.iterrows():
        best_score = 0
        best_match = None
        for sponsor_name in sponsor_names:
            score = fuzz.ratio(job["_clean_company"], sponsor_name)
            if score > best_score:
                best_score = score
                best_match = sponsor_name
        if best_score >= FUZZY_MATCH_THRESHOLD:
            job_dict = job.to_dict()
            job_dict["_matched_sponsor"] = best_match
            job_dict["_match_score"] = best_score
            matches.append(job_dict)

    return pd.DataFrame(matches)

# ============================================================
# Main
# ============================================================
def main():
    if not APIFY_API_TOKEN:
        raise SystemExit(
            "APIFY_API_TOKEN not set. Create a .env file (see comments at the "
            "top of this script) or export it in your shell: "
            "export APIFY_API_TOKEN=your_token_here"
        )
    if not SPONSOR_CSV_URL:
        raise SystemExit(
            "SPONSOR_CSV_URL not set. Create a .env file (see comments at the "
            "top of this script) or export it in your shell."
        )

    client = ApifyClient(APIFY_API_TOKEN)

    sponsors_df = load_sponsors(SPONSOR_CSV_URL)
    # Set restrict_to_west_midlands=True below if you only want WM-headquartered sponsors.
    # Leave False to also catch national companies (banks, consultancies) headquartered
    # elsewhere but hiring in Birmingham/West Midlands.
    filtered_sponsors = filter_sponsors(sponsors_df, restrict_to_west_midlands=False)
    print(f"{len(filtered_sponsors):,} A-rated Skilled Worker sponsors loaded.")

    jobs_df = scrape_jobs(client)
    print(f"{len(jobs_df):,} live job postings scraped (any 'Analyst' title).")

    if jobs_df.empty:
        print("No jobs found — check search terms/location.")
        return

    jobs_df = filter_by_date(jobs_df)
    print(type(jobs_df["description"].iloc[0]))
    print(jobs_df["description"].iloc[0])

    if jobs_df.empty:
        print("No roles left after date filtering.")
        return

    skilled_jobs = filter_by_skills(jobs_df)
    print(f"{len(skilled_jobs):,} roles remain after requiring "
          f"{MIN_SKILL_MATCHES}+ of: {list(SKILL_GROUPS.keys())}")

    if skilled_jobs.empty:
        print("No roles matched the skill filter — try lowering MIN_SKILL_MATCHES.")
        return

    matched = match_jobs_to_sponsors(skilled_jobs, filtered_sponsors)
    matched.sort_values(by=["_match_score", "_skill_match_count"], ascending=False, inplace=True)

    out_path = "sponsored_data_analyst_roles.csv"
    matched.to_csv(out_path, index=False)
    print(f"\n{len(matched):,} live roles matched to sponsoring companies.")
    print(f"Saved to {out_path}")

if __name__ == "__main__":
    main()
