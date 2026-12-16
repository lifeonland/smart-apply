"""Pillar 2: Multi-Portal & Global Remote Job Discovery with Strict Deduplication."""

from __future__ import annotations

import hashlib
import logging
import re
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Iterable
from urllib.parse import quote_plus, urlparse

import httpx

from core.config import AppConfig
from core.models import FactLedger, JobPosting, utc_now_iso
from core.storage import get_logged_job_keys

logger = logging.getLogger(__name__)


def compute_job_id(company: str, title: str, job_url: str) -> str:
    """Generate a deterministic 12-character job identifier."""
    clean_url = (job_url or "").strip().split("?")[0].rstrip("/").lower()
    raw = f"{company.strip().lower()}|{title.strip().lower()}|{clean_url}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:12]


def detect_preferred_resume_format(description: str) -> str:
    """Detect whether a JD explicitly prefers `.docx` or defaults to `.pdf`."""
    text = (description or "").lower()
    docx_cues = (
        "docx",
        "word format",
        "microsoft word",
        "ms word",
        ".doc format",
        "word document",
    )
    if any(cue in text for cue in docx_cues) and "pdf only" not in text:
        return "docx"
    return "pdf"


def _parse_iso_datetime(value: str | None) -> datetime | None:
    if not value:
        return None
    raw = str(value).strip()
    if not raw:
        return None
    try:
        if raw.isdigit():
            ts = int(raw)
            if ts > 10_000_000_000:
                ts = ts // 1000
            return datetime.fromtimestamp(ts, tz=timezone.utc)
        normalized = raw.replace("Z", "+00:00")
        dt = datetime.fromisoformat(normalized)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except Exception:
        return None


def _is_within_hours(posted_at: str | None, hours_old: int) -> bool:
    if hours_old <= 0:
        return True
    dt = _parse_iso_datetime(posted_at)
    if dt is None:
        return True
    cutoff = datetime.now(timezone.utc) - timedelta(hours=hours_old)
    return dt >= cutoff


def _matches_role_keywords(title: str, description: str, role_queries: Iterable[str]) -> bool:
    haystack = f"{title} {description[:500]}".lower()
    for role in role_queries:
        tokens = [t for t in re.findall(r"[a-z0-9]+", role.lower()) if len(t) > 2]
        if not tokens:
            continue
        matched = sum(1 for tok in tokens if tok in haystack)
        if matched >= max(1, len(tokens) // 2):
            return True
    return False


_COUNTRY_LOCATION_ALIASES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("Ireland", ("ireland", "dublin", "cork", "galway", "limerick")),
    ("UK", ("united kingdom", "london", "manchester", "edinburgh", "birmingham", "bristol", "scotland", "england")),
    ("India", ("india", "bengaluru", "bangalore", "mumbai", "hyderabad", "delhi", "pune", "chennai", "noida", "gurgaon", "gurugram")),
    ("Canada", ("canada", "toronto", "vancouver", "montreal", "ottawa", "calgary")),
    ("Germany", ("germany", "deutschland", "berlin", "munich", "hamburg", "frankfurt")),
    ("Netherlands", ("netherlands", "amsterdam", "rotterdam", "utrecht", "eindhoven")),
    ("France", ("france", "paris", "lyon", "marseille", "toulouse")),
    ("Spain", ("spain", "madrid", "barcelona", "valencia")),
    ("Switzerland", ("switzerland", "zurich", "zürich", "geneva", "basel")),
    ("Sweden", ("sweden", "stockholm", "gothenburg")),
    ("Poland", ("poland", "warsaw", "krakow", "wroclaw")),
    ("Italy", ("italy", "milan", "rome", "turin")),
    ("Portugal", ("portugal", "lisbon", "porto")),
    ("Belgium", ("belgium", "brussels", "antwerp")),
    ("Austria", ("austria", "vienna")),
    ("Denmark", ("denmark", "copenhagen")),
    ("Norway", ("norway", "oslo")),
    ("Finland", ("finland", "helsinki")),
    ("Australia", ("australia", "sydney", "melbourne", "brisbane", "perth")),
    ("New Zealand", ("new zealand", "auckland", "wellington")),
    ("Singapore", ("singapore",)),
    ("United Arab Emirates", ("united arab emirates", "uae", "dubai", "abu dhabi")),
    ("Japan", ("japan", "tokyo", "osaka")),
    ("South Korea", ("south korea", "seoul")),
    ("Israel", ("israel", "tel aviv")),
    ("Saudi Arabia", ("saudi arabia", "riyadh", "jeddah")),
    ("Qatar", ("qatar", "doha")),
    ("Kuwait", ("kuwait",)),
    ("Oman", ("oman", "muscat")),
    ("Bahrain", ("bahrain", "manama")),
    ("Czech Republic", ("czech republic", "czechia", "prague")),
    ("Hungary", ("hungary", "budapest")),
    ("Romania", ("romania", "bucharest", "cluj")),
    ("Greece", ("greece", "athens")),
    ("Turkey", ("turkey", "turkiye", "istanbul", "ankara")),
    ("Ukraine", ("ukraine", "kyiv")),
    ("Luxembourg", ("luxembourg",)),
    ("Hong Kong", ("hong kong",)),
    ("Taiwan", ("taiwan", "taipei")),
    ("Malaysia", ("malaysia", "kuala lumpur")),
    ("Indonesia", ("indonesia", "jakarta", "bali")),
    ("Philippines", ("philippines", "manila")),
    ("Thailand", ("thailand", "bangkok")),
    ("Vietnam", ("vietnam", "ho chi minh", "hanoi")),
    ("Pakistan", ("pakistan", "karachi", "lahore", "islamabad")),
    ("South Africa", ("south africa", "cape town", "johannesburg")),
    ("Nigeria", ("nigeria", "lagos", "abuja")),
    ("Egypt", ("egypt", "cairo")),
    ("Morocco", ("morocco", "casablanca")),
    ("Argentina", ("argentina", "buenos aires")),
    ("Brazil", ("brazil", "brasil", "sao paulo", "rio de janeiro")),
    ("Chile", ("chile", "santiago")),
    ("Colombia", ("colombia", "bogota", "medellin")),
    ("Costa Rica", ("costa rica", "san jose")),
    ("Ecuador", ("ecuador", "quito")),
    ("Mexico", ("mexico", "mexico city", "guadalajara", "monterrey")),
    ("Panama", ("panama",)),
    ("Peru", ("peru", "lima")),
    ("Uruguay", ("uruguay", "montevideo")),
    ("Venezuela", ("venezuela", "caracas")),
    ("China", ("china", "shanghai", "beijing", "shenzhen")),
)


def _infer_jobspy_country(location: str) -> str:
    loc_lower = (location or "").lower()
    tokens = set(re.findall(r"[a-z]+", loc_lower))
    for country_name, aliases in _COUNTRY_LOCATION_ALIASES:
        for alias in aliases:
            if " " in alias and alias in loc_lower:
                return country_name
            if alias in tokens:
                return country_name
    if "uk" in tokens:
        return "UK"
    return "USA"


def fetch_jobspy_jobs(
    role_queries: list[str],
    locations: list[str],
    hours_old: int = 4,
    results_per_query: int = 10,
    portals: list[str] | None = None,
    fetch_linkedin_description: bool = False,
) -> list[JobPosting]:
    """Fetch fresh jobs from LinkedIn, Indeed, Glassdoor, and Naukri via python-jobspy."""
    try:
        from jobspy import scrape_jobs
    except Exception as exc:
        logger.warning("python-jobspy unavailable: %s", exc)
        return []

    target_portals = portals or ["linkedin", "indeed", "glassdoor", "naukri"]
    collected: list[JobPosting] = []

    for role in role_queries[:3]:
        for raw_location in locations[:2]:
            location = "Remote" if raw_location.strip().lower() in {"global remote", "worldwide remote"} else raw_location
            country = _infer_jobspy_country(location)
            active_sites = list(target_portals)
            if "naukri" in active_sites and country != "India" and "remote" not in location.lower():
                active_sites = [s for s in active_sites if s != "naukri"]

            for site in active_sites:
                try:
                    kwargs: dict = {
                        "site_name": [site],
                        "search_term": role,
                        "location": location,
                        "results_wanted": results_per_query,
                        "hours_old": hours_old,
                        "country_indeed": country,
                        "linkedin_fetch_description": fetch_linkedin_description,
                    }
                    if site == "google":
                        kwargs["google_search_term"] = f"{role} jobs {location}"
                    df = scrape_jobs(**kwargs)
                except Exception as exc:
                    logger.warning("JobSpy %s failed for '%s' in '%s': %s", site, role, location, exc)
                    continue

                if df is None or df.empty:
                    continue

                for _, row in df.iterrows():
                    title = str(row.get("title") or "").strip()
                    company = str(row.get("company") or "Unknown").strip()
                    raw_job_url = str(row.get("job_url") or "").strip()
                    raw_direct = str(row.get("job_url_direct") or "").strip()
                    if raw_direct.lower() in {"", "nan", "none", "null"}:
                        raw_direct = ""
                    if raw_job_url.lower() in {"", "nan", "none", "null"}:
                        raw_job_url = ""
                    job_url = raw_job_url or raw_direct
                    apply_url = raw_direct or job_url
                    if not title or not job_url:
                        continue
                    description = str(row.get("description") or "").strip()
                    loc_str = str(row.get("location") or location).strip()
                    is_remote = bool(row.get("is_remote")) or ("remote" in loc_str.lower())
                    min_amt = row.get("min_amount")
                    max_amt = row.get("max_amount")
                    currency = row.get("currency") or ""
                    salary_text = ""
                    if min_amt and str(min_amt) != "nan":
                        salary_text = f"{currency} {min_amt}"
                        if max_amt and str(max_amt) != "nan":
                            salary_text += f"-{max_amt}"

                    collected.append(
                        JobPosting(
                            job_id=compute_job_id(company, title, job_url),
                            title=title,
                            company=company,
                            location=loc_str or "Remote",
                            is_remote=is_remote,
                            portal=site,
                            job_url=job_url,
                            apply_url=apply_url,
                            description=description,
                            posted_at=str(row.get("date_posted") or ""),
                            salary_text=salary_text.strip(),
                            employment_type=str(row.get("job_type") or ""),
                            preferred_resume_format=detect_preferred_resume_format(description),
                        )
                    )
    return collected


def fetch_remotive_jobs(
    role_queries: list[str],
    hours_old: int = 24,
    timeout: float = 8.0,
) -> list[JobPosting]:
    """Fetch remote-first global roles from the Remotive public API."""
    url = "https://remotive.com/api/remote-jobs"
    jobs: list[JobPosting] = []
    try:
        with httpx.Client(timeout=timeout, follow_redirects=True) as client:
            resp = client.get(url, params={"limit": 100})
            resp.raise_for_status()
            payload = resp.json()
    except Exception as exc:
        logger.warning("Remotive API fetch failed: %s", exc)
        return []

    for item in payload.get("jobs", []):
        title = str(item.get("title") or "").strip()
        company = str(item.get("company_name") or "Unknown").strip()
        job_url = str(item.get("url") or "").strip()
        description = re.sub(r"<[^>]+>", " ", str(item.get("description") or ""))
        description = re.sub(r"\s+", " ", description).strip()
        posted_at = str(item.get("publication_date") or "")
        if not title or not job_url:
            continue
        if role_queries and not _matches_role_keywords(title, description, role_queries):
            continue
        if not _is_within_hours(posted_at, max(hours_old, 24)):
            continue
        jobs.append(
            JobPosting(
                job_id=compute_job_id(company, title, job_url),
                title=title,
                company=company,
                location=str(item.get("candidate_required_location") or "Worldwide Remote"),
                is_remote=True,
                portal="remotive",
                job_url=job_url,
                apply_url=job_url,
                description=description,
                posted_at=posted_at,
                salary_text=str(item.get("salary") or ""),
                employment_type=str(item.get("job_type") or ""),
                preferred_resume_format=detect_preferred_resume_format(description),
            )
        )
    return jobs


def fetch_himalayas_jobs(
    role_queries: list[str],
    hours_old: int = 24,
    timeout: float = 8.0,
) -> list[JobPosting]:
    """Fetch remote-first global roles from the Himalayas public API."""
    url = "https://himalayas.app/jobs/api"
    jobs: list[JobPosting] = []
    try:
        with httpx.Client(timeout=timeout, follow_redirects=True) as client:
            resp = client.get(url, params={"limit": 50})
            resp.raise_for_status()
            payload = resp.json()
    except Exception as exc:
        logger.warning("Himalayas API fetch failed: %s", exc)
        return []

    for item in payload.get("jobs", []):
        title = str(item.get("title") or "").strip()
        company = str(item.get("companyName") or "Unknown").strip()
        job_url = str(item.get("applicationLink") or item.get("guid") or "").strip()
        description = re.sub(r"<[^>]+>", " ", str(item.get("description") or item.get("excerpt") or ""))
        description = re.sub(r"\s+", " ", description).strip()
        posted_at = str(item.get("pubDate") or "")
        if not title or not job_url:
            continue
        if role_queries and not _matches_role_keywords(title, description, role_queries):
            continue
        if not _is_within_hours(posted_at, max(hours_old, 24)):
            continue

        loc_restr = item.get("locationRestrictions") or []
        location = ", ".join(loc_restr) if isinstance(loc_restr, list) and loc_restr else "Worldwide Remote"
        min_sal = item.get("minSalary")
        max_sal = item.get("maxSalary")
        cur = item.get("currency") or "USD"
        salary_text = f"{cur} {min_sal}-{max_sal}" if min_sal and max_sal else ""

        jobs.append(
            JobPosting(
                job_id=compute_job_id(company, title, job_url),
                title=title,
                company=company,
                location=location,
                is_remote=True,
                portal="himalayas",
                job_url=job_url,
                apply_url=job_url,
                description=description,
                posted_at=posted_at,
                salary_text=salary_text,
                employment_type=str(item.get("employmentType") or ""),
                preferred_resume_format=detect_preferred_resume_format(description),
            )
        )
    return jobs


def _extract_ats_company_from_url(url: str) -> tuple[str, str]:
    parsed = urlparse(url)
    host = parsed.netloc.lower()
    parts = [p for p in parsed.path.split("/") if p]
    slug = parts[0] if parts else "company"
    portal_map = (
        ("greenhouse.io", "greenhouse"),
        ("lever.co", "lever"),
        ("ashbyhq.com", "ashby"),
        ("workable.com", "workable"),
        ("smartrecruiters.com", "smartrecruiters"),
        ("rippling.com", "rippling"),
        ("myworkdayjobs.com", "workday"),
        ("recruitee.com", "recruitee"),
        ("wellfound.com", "wellfound"),
        ("instahyre.com", "instahyre"),
        ("cutshort.io", "cutshort"),
        ("builtin.com", "builtin"),
        ("hirist.tech", "hirist"),
        ("foundit.in", "foundit"),
        ("ycombinator.com", "yc_jobs"),
    )
    for domain, label in portal_map:
        if domain in host:
            if domain == "myworkdayjobs.com":
                slug = host.split(".")[0]
            elif domain == "recruitee.com":
                slug = host.split(".")[0]
            elif domain in {"wellfound.com", "ycombinator.com"} and len(parts) >= 2 and parts[0] in {"company", "companies"}:
                slug = parts[1]
            return label, slug
    return "ats_xray", slug


def fetch_remoteok_jobs(
    role_queries: list[str],
    hours_old: int = 24,
    timeout: float = 8.0,
) -> list[JobPosting]:
    """Fetch remote global roles from the RemoteOK public JSON feed."""
    url = "https://remoteok.com/api"
    jobs: list[JobPosting] = []
    try:
        with httpx.Client(
            timeout=timeout,
            follow_redirects=True,
            headers={"User-Agent": "Mozilla/5.0 (compatible; Smart-Apply/0.1)"},
        ) as client:
            resp = client.get(url)
            resp.raise_for_status()
            payload = resp.json()
    except Exception as exc:
        logger.warning("RemoteOK API fetch failed: %s", exc)
        return []

    items = payload[1:] if isinstance(payload, list) and len(payload) > 1 else []
    for item in items:
        if not isinstance(item, dict):
            continue
        title = str(item.get("position") or "").strip()
        company = str(item.get("company") or "Unknown").strip()
        job_url = str(item.get("apply_url") or item.get("url") or "").strip()
        tags = " ".join(item.get("tags") or [])
        raw_desc = str(item.get("description") or "")
        description = re.sub(r"<[^>]+>", " ", f"{raw_desc} {tags}").strip()
        description = re.sub(r"\s+", " ", description)
        posted_at = str(item.get("date") or item.get("epoch") or "")
        if not title or not job_url:
            continue
        if role_queries and not _matches_role_keywords(title, description, role_queries):
            continue
        if not _is_within_hours(posted_at, max(hours_old, 24)):
            continue

        min_s, max_s = item.get("salary_min"), item.get("salary_max")
        salary_text = f"USD {min_s}-{max_s}" if min_s and max_s else ""
        jobs.append(
            JobPosting(
                job_id=compute_job_id(company, title, job_url),
                title=title,
                company=company,
                location=str(item.get("location") or "Worldwide Remote"),
                is_remote=True,
                portal="remoteok",
                job_url=job_url,
                apply_url=job_url,
                description=description,
                posted_at=posted_at,
                salary_text=salary_text,
                preferred_resume_format=detect_preferred_resume_format(description),
            )
        )
    return jobs


def fetch_jobicy_jobs(
    role_queries: list[str],
    hours_old: int = 24,
    timeout: float = 8.0,
) -> list[JobPosting]:
    """Fetch remote global roles across all industries from the Jobicy public API."""
    url = "https://jobicy.com/api/v2/remote-jobs"
    jobs: list[JobPosting] = []
    try:
        with httpx.Client(
            timeout=timeout,
            follow_redirects=True,
            headers={"User-Agent": "Mozilla/5.0 (compatible; Smart-Apply/0.1)"},
        ) as client:
            resp = client.get(url, params={"count": 50})
            resp.raise_for_status()
            payload = resp.json()
    except Exception as exc:
        logger.warning("Jobicy API fetch failed: %s", exc)
        return []

    for item in payload.get("jobs", []):
        title = str(item.get("jobTitle") or "").strip()
        company = str(item.get("companyName") or "Unknown").strip()
        job_url = str(item.get("url") or "").strip()
        raw_desc = str(item.get("jobDescription") or item.get("jobExcerpt") or "")
        description = re.sub(r"<[^>]+>", " ", raw_desc)
        description = re.sub(r"\s+", " ", description).strip()
        posted_at = str(item.get("pubDate") or "")
        if not title or not job_url:
            continue
        if role_queries and not _matches_role_keywords(title, description, role_queries):
            continue
        if not _is_within_hours(posted_at, max(hours_old, 24)):
            continue

        min_s, max_s = item.get("salaryMin"), item.get("salaryMax")
        cur = item.get("salaryCurrency") or "USD"
        salary_text = f"{cur} {min_s}-{max_s}" if min_s and max_s else ""
        job_type = item.get("jobType")
        if isinstance(job_type, list):
            job_type = ", ".join(str(x) for x in job_type)
        jobs.append(
            JobPosting(
                job_id=compute_job_id(company, title, job_url),
                title=title,
                company=company,
                location=str(item.get("jobGeo") or "Worldwide Remote"),
                is_remote=True,
                portal="jobicy",
                job_url=job_url,
                apply_url=job_url,
                description=description,
                posted_at=posted_at,
                salary_text=salary_text,
                employment_type=str(job_type or ""),
                preferred_resume_format=detect_preferred_resume_format(description),
            )
        )
    return jobs


def fetch_ats_xray_jobs(
    role_queries: list[str],
    hours_old: int = 24,
    timeout: float = 4.0,
) -> list[JobPosting]:
    """Run direct ATS & niche portal X-Ray discovery (Greenhouse, Lever, Ashby, Workable, Wellfound, Instahyre, etc.)."""
    jobs: list[JobPosting] = []
    seen_urls: set[str] = set()

    xray_clusters = [
        (
            "(site:boards.greenhouse.io OR site:jobs.lever.co OR site:jobs.ashbyhq.com "
            "OR site:apply.workable.com OR site:jobs.smartrecruiters.com OR site:ats.rippling.com OR site:myworkdayjobs.com)",
            r'https?://(?:boards\.greenhouse\.io|jobs\.lever\.co|jobs\.ashbyhq\.com|apply\.workable\.com|jobs\.smartrecruiters\.com|ats\.rippling\.com|[a-z0-9-]+\.myworkdayjobs\.com)/[^\s"&<>]+',
        ),
        (
            "(site:wellfound.com/jobs OR site:instahyre.com OR site:cutshort.io "
            "OR site:builtin.com/job OR site:hirist.tech OR site:foundit.in OR site:ycombinator.com/companies)",
            r'https?://(?:www\.)?(?:wellfound\.com|instahyre\.com|cutshort\.io|builtin\.com|hirist\.tech|foundit\.in|ycombinator\.com)/[^\s"&<>]+',
        ),
    ]

    with httpx.Client(
        timeout=timeout,
        follow_redirects=True,
        headers={"User-Agent": "Mozilla/5.0 (compatible; Smart-Apply/0.1)"},
    ) as client:
        for role in role_queries[:2]:
            for site_filter, link_regex in xray_clusters:
                query = f'{site_filter} "{role}"'
                ddg_url = f"https://html.duckduckgo.com/html/?q={quote_plus(query)}"
                try:
                    resp = client.get(ddg_url)
                    if resp.status_code != 200:
                        continue
                    links = re.findall(link_regex, resp.text)
                except Exception as exc:
                    logger.warning("ATS/Niche X-Ray query failed for '%s': %s", role, exc)
                    continue

                for raw_link in links[:10]:
                    clean_link = raw_link.rstrip(".,;)")
                    if clean_link in seen_urls:
                        continue
                    seen_urls.add(clean_link)
                    portal, company_slug = _extract_ats_company_from_url(clean_link)
                    company_name = company_slug.replace("-", " ").title()

                    title = role
                    description = ""
                    posted_at = utc_now_iso()

                    try:
                        if portal == "greenhouse":
                            m = re.search(r"/jobs/(\d+)", clean_link)
                            if m:
                                api_url = f"https://boards-api.greenhouse.io/v1/boards/{company_slug}/jobs/{m.group(1)}"
                                r = client.get(api_url)
                                if r.status_code == 200:
                                    data = r.json()
                                    title = data.get("title") or title
                                    description = re.sub(r"<[^>]+>", " ", data.get("content") or "")
                                    posted_at = data.get("updated_at") or posted_at
                        elif portal == "lever":
                            parts = [p for p in urlparse(clean_link).path.split("/") if p]
                            if len(parts) >= 2:
                                api_url = f"https://api.lever.co/v0/postings/{company_slug}/{parts[1]}"
                                r = client.get(api_url)
                                if r.status_code == 200:
                                    data = r.json()
                                    title = data.get("text") or title
                                    description = data.get("descriptionPlain") or ""
                    except Exception:
                        pass

                    if not _is_within_hours(posted_at, max(hours_old, 24)):
                        continue

                    description = re.sub(r"\s+", " ", description).strip()
                    jobs.append(
                        JobPosting(
                            job_id=compute_job_id(company_name, title, clean_link),
                            title=title,
                            company=company_name,
                            location="Remote",
                            is_remote=True,
                            portal=portal,
                            job_url=clean_link,
                            apply_url=clean_link,
                            description=description or f"Direct {portal.title()} posting for {title} at {company_name}.",
                            posted_at=posted_at,
                            preferred_resume_format=detect_preferred_resume_format(description),
                        )
                    )
    return jobs


def deduplicate_jobs(jobs: Iterable[JobPosting], config: AppConfig) -> list[JobPosting]:
    """Strictly deduplicate discovered jobs against output/applications_log.csv and current batch."""
    logged_ids, logged_urls, logged_sigs = get_logged_job_keys(config)

    unique: list[JobPosting] = []
    batch_ids: set[str] = set()
    batch_urls: set[str] = set()
    batch_sigs: set[tuple[str, str]] = set()

    for job in jobs:
        norm_url = job.job_url.strip().rstrip("/").lower()
        sig = (job.company.strip().lower(), job.title.strip().lower())
        if (
            job.job_id in logged_ids
            or norm_url in logged_urls
            or sig in logged_sigs
            or job.job_id in batch_ids
            or norm_url in batch_urls
            or sig in batch_sigs
        ):
            continue
        batch_ids.add(job.job_id)
        batch_urls.add(norm_url)
        batch_sigs.add(sig)
        unique.append(job)
    return unique


def _fetch_linkedin_guest_description(job: JobPosting, timeout: float = 5.0) -> str:
    """Fetch full JD text for a deduplicated LinkedIn job via public guest jobPosting endpoint."""
    m = re.search(r"/view/(\d+)|-(\d{8,})", job.job_url)
    if not m:
        return job.description
    job_num = m.group(1) or m.group(2)
    guest_url = f"https://www.linkedin.com/jobs-guest/jobs/api/jobPosting/{job_num}"
    try:
        with httpx.Client(
            timeout=timeout,
            follow_redirects=True,
            headers={"User-Agent": "Mozilla/5.0 (compatible; Smart-Apply/0.1)"},
        ) as client:
            resp = client.get(guest_url)
            if resp.status_code != 200:
                return job.description
            text = re.sub(r"<[^>]+>", " ", resp.text)
            text = re.sub(r"\s+", " ", text).strip()
            return text[:8000] if len(text) > 120 else job.description
    except Exception:
        return job.description


def enrich_missing_descriptions(jobs: list[JobPosting], max_workers: int = 8) -> list[JobPosting]:
    """Concurrently backfill empty JD descriptions for selected LinkedIn jobs before Fit Gate."""
    targets = [j for j in jobs if j.portal == "linkedin" and len((j.description or "").strip()) < 80]
    if not targets:
        return jobs

    with ThreadPoolExecutor(max_workers=min(max_workers, len(targets))) as pool:
        future_map = {pool.submit(_fetch_linkedin_guest_description, job): job for job in targets}
        for future in as_completed(future_map):
            job = future_map[future]
            try:
                desc = future.result()
                if desc:
                    job.description = desc
                    job.preferred_resume_format = detect_preferred_resume_format(desc)  # type: ignore[assignment]
            except Exception:
                pass
    return jobs


def _title_relevance_score(job: JobPosting, role_queries: list[str]) -> int:
    title_l = (job.title or "").lower()
    best = 0
    for role in role_queries:
        toks = [t for t in re.findall(r"[a-z0-9]+", role.lower()) if len(t) > 2]
        if not toks:
            continue
        hits = sum(1 for t in toks if t in title_l)
        best = max(best, int((hits / len(toks)) * 100))
    return best


def _rank_and_interleave(jobs: list[JobPosting], role_queries: list[str]) -> list[JobPosting]:
    """Prioritize strong title matches while interleaving across portals so niche boards appear too."""
    by_portal: dict[str, list[JobPosting]] = {}
    for j in jobs:
        by_portal.setdefault(j.portal, []).append(j)
    for portal_jobs in by_portal.values():
        portal_jobs.sort(key=lambda j: _title_relevance_score(j, role_queries), reverse=True)

    # Round-robin across portals sorted by each portal's top match score
    ordered_portals = sorted(
        by_portal.keys(),
        key=lambda p: _title_relevance_score(by_portal[p][0], role_queries),
        reverse=True,
    )
    interleaved: list[JobPosting] = []
    idx = 0
    while True:
        added = False
        for p in ordered_portals:
            plist = by_portal[p]
            if idx < len(plist):
                interleaved.append(plist[idx])
                added = True
        if not added:
            break
        idx += 1
    return interleaved


_CLOSED_JOB_CUES = (
    "no longer accepting applications",
    "this job has expired",
    "position has been filled",
    "this job is no longer available",
    "role has been closed",
    "job posting has expired",
    "couldn't find that job",
    "job not found",
    "job you are looking for is no longer",
)


def is_posting_likely_open(job: JobPosting, check_http: bool = True, timeout: float = 2.5) -> bool:
    """Filter out obvious expired/ghost jobs and dead 404/410 ATS URLs."""
    text_l = f"{job.title} {job.description}".lower()
    if any(cue in text_l for cue in _CLOSED_JOB_CUES):
        return False
    if not check_http:
        return True
    # Probe direct ATS / open-API URLs for both hard 404/410 and soft closed-job notices
    url_l = (job.apply_url or job.job_url or "").lower()
    if url_l in {"", "nan", "none", "null"}:
        return False
    ats_domains = ("greenhouse.io", "lever.co", "ashbyhq.com", "workable.com", "smartrecruiters.com", "grnh.se")
    if any(d in url_l for d in (*ats_domains, "remotive.com", "remoteok.com")):
        try:
            with httpx.Client(
                timeout=timeout,
                follow_redirects=True,
                headers={"User-Agent": "Mozilla/5.0 (compatible; Smart-Apply/0.1)"},
            ) as client:
                r = client.head(url_l)
                if r.status_code in {404, 410}:
                    return False
                if any(d in url_l for d in ats_domains) and (r.status_code == 405 or len((job.description or "").strip()) < 200):
                    get_resp = client.get(url_l)
                    if get_resp.status_code in {404, 410}:
                        return False
                    body_snippet = get_resp.text[:8000].lower()
                    if any(cue in body_snippet for cue in _CLOSED_JOB_CUES):
                        return False
        except Exception:
            return True
    return True


def filter_valid_live_jobs(jobs: list[JobPosting], check_http: bool = True) -> list[JobPosting]:
    """Concurrently drop expired/ghost jobs so Smart Apply focuses only on valid open roles."""
    if not jobs:
        return []
    kept: list[JobPosting] = []
    with ThreadPoolExecutor(max_workers=min(8, len(jobs))) as pool:
        future_map = {pool.submit(is_posting_likely_open, j, check_http): j for j in jobs}
        for fut in as_completed(future_map):
            job = future_map[fut]
            try:
                if fut.result():
                    kept.append(job)
            except Exception:
                kept.append(job)
    # Preserve original ranked order
    kept_ids = {j.job_id for j in kept}
    return [j for j in jobs if j.job_id in kept_ids]


def discover_jobs(
    ledger: FactLedger,
    config: AppConfig,
    hours_old: int | None = None,
    include_jobspy: bool = True,
    include_remote_apis: bool = True,
    include_ats_xray: bool = True,
    limit: int | None = None,
    on_progress: Callable[[str, int, int, int], None] | None = None,
    stats_out: dict[str, Any] | None = None,
) -> list[JobPosting]:
    """Aggregate fresh jobs concurrently across all portals, remote APIs, ATS & niche boards."""
    resolved_hours = hours_old if hours_old is not None else config.discovery_hours_old
    roles = ledger.preferences.target_roles or ([ledger.headline] if ledger.headline else ["Operations Lead"])
    locations = ledger.preferences.target_locations or ([ledger.location] if ledger.location else ["Remote"])
    per_query = min(50, max(15, limit)) if limit else 20
    is_india_candidate = _infer_jobspy_country(ledger.location) == "India" or any(
        _infer_jobspy_country(loc) == "India" for loc in locations
    )

    tasks: list[tuple[str, Callable[[], list[JobPosting]]]] = []
    if include_remote_apis:
        tasks.append(("Remotive", lambda: fetch_remotive_jobs(roles, hours_old=resolved_hours)))
        tasks.append(("Himalayas", lambda: fetch_himalayas_jobs(roles, hours_old=resolved_hours)))
        tasks.append(("RemoteOK", lambda: fetch_remoteok_jobs(roles, hours_old=resolved_hours)))
        tasks.append(("Jobicy", lambda: fetch_jobicy_jobs(roles, hours_old=resolved_hours)))
    if include_ats_xray:
        tasks.append(
            ("ATS & Niche Portals", lambda: fetch_ats_xray_jobs(roles[:2], hours_old=resolved_hours))
        )
    if include_jobspy:
        for site in ("linkedin", "indeed", "glassdoor", "naukri"):
            for role in roles[:2]:
                for loc in locations[:2]:
                    if site == "naukri":
                        loc_country = _infer_jobspy_country(loc)
                        if not (loc_country == "India" or ("remote" in loc.lower() and is_india_candidate)):
                            continue
                    label = site.title()
                    tasks.append(
                        (
                            f"{label} ({role[:18]})",
                            lambda s=site, r=role, l=loc: fetch_jobspy_jobs(
                                [r],
                                [l],
                                hours_old=resolved_hours,
                                results_per_query=per_query,
                                portals=[s],
                                fetch_linkedin_description=False,
                            ),
                        )
                    )

    if not tasks:
        if stats_out is not None:
            stats_out.update(
                {
                    "sources_checked": 0,
                    "raw_fetched": 0,
                    "unique_after_dedup": 0,
                    "selected_for_live_check": 0,
                    "closed_filtered": 0,
                    "live_jobs_returned": 0,
                    "per_source_counts": {},
                }
            )
        return []

    raw_jobs: list[JobPosting] = []
    per_source_counts: dict[str, int] = {}
    total_sources = len(tasks)
    completed_sources = 0

    with ThreadPoolExecutor(max_workers=min(10, total_sources)) as pool:
        future_map = {pool.submit(fn): name for name, fn in tasks}
        for future in as_completed(future_map):
            source_name = future_map[future]
            completed_sources += 1
            batch: list[JobPosting] = []
            try:
                batch = future.result() or []
                raw_jobs.extend(batch)
            except Exception as exc:
                logger.warning("Discovery source %s failed: %s", source_name, exc)
            per_source_counts[source_name] = len(batch)
            if on_progress is not None:
                on_progress(source_name, len(batch), completed_sources, total_sources)

    deduped = deduplicate_jobs(raw_jobs, config)
    ranked = _rank_and_interleave(deduped, roles)
    selected = ranked[:limit] if limit else ranked
    enriched = enrich_missing_descriptions(selected)
    live_jobs = filter_valid_live_jobs(enriched)
    if stats_out is not None:
        stats_out.update(
            {
                "sources_checked": completed_sources,
                "raw_fetched": len(raw_jobs),
                "unique_after_dedup": len(deduped),
                "selected_for_live_check": len(selected),
                "closed_filtered": max(0, len(selected) - len(live_jobs)),
                "live_jobs_returned": len(live_jobs),
                "per_source_counts": per_source_counts,
            }
        )
    return live_jobs
