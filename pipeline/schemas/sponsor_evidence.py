"""Country-specific employer evidence used for review badges, independently of role eligibility."""

import json
import re
from datetime import date
from functools import cache
from pathlib import Path
from urllib.parse import urlsplit

from .identity import strip_html
from .location import classify_location_country
from .normalization import _location_value_text

SPONSORSHIP_DENIAL_PATTERNS = tuple(re.compile(pattern, re.IGNORECASE) for pattern in (
    r"\bno\s+(?:visa\s+)?sponsorship\b",
    r"\b(?:do not|don't|cannot|can't|unable to|will not|won't)\s+(?:sponsor(?:ship)?|(?:offer|provide|support)\s+(?:work\s+)?visa sponsorship)\b",
    r"\b(?:do not|don't|cannot|can't|unable to|will not|won't)\s+(?:offer|provide)\s+sponsorship\b",
    r"\b(?:must (?:already )?(?:have|hold)|require[ds]? to (?:have|hold))\s+(?:full|unrestricted|existing) (?:\w+ )?work rights\b",
    r"\b(?:visa\s+)?sponsorship\s+(?:(?:is\s+|will\s+|can\s+)?not\s+(?:be\s+)?(?:available|provided|offered|supported)|(?:is\s+)?unavailable)\b",
    r"\bkeine?[nm]?\s+(?:vis[a-z]*[- ]?(?:sponsoring|unterstützung)|unterstützung bei der beantragung eines visums)\b",
))

CATALOG_COUNTRIES = frozenset({"AU", "CA", "AE", "SG", "DE"})
_CATALOG_DIR = Path(__file__).resolve().parents[1] / "defaults" / "sponsor_evidence"
# Only these bulk sources may generate a posting badge.
_ACTIVE_BULK_FILES = {"AU": ("AU.json", "AU-standard.json"), "DE": ("DE.json",)}
_BLOCKERS = frozenset({
    "EXPLICIT_NO_SPONSORSHIP", "EXISTING_WORK_RIGHTS_REQUIRED", "SPONSORSHIP_OR_OFFSHORE_HIRING_DENIED",
    "LOCAL_CANDIDATE_REQUIRED", "CLEARANCE_OR_NATIONALITY_RESTRICTION", "NO_SPONSORSHIP",
})
_PROVINCES = {
    "NL": {"nl", "newfoundland and labrador", "newfoundland & labrador", "ca-nl"},
    "NB": {"nb", "new brunswick", "nouveau-brunswick", "ca-nb"},
    "NS": {"ns", "nova scotia", "nouvelle-écosse", "ca-ns"},
    "PE": {"pe", "pei", "prince edward island", "île-du-prince-édouard", "ca-pe"},
    "BC": {"bc", "british columbia", "colombie-britannique", "ca-bc"},
    "QC": {"qc", "quebec", "québec", "ca-qc"},
}
_RESEARCH_TITLE = re.compile(
    r"\b(?:post[- ]?doc(?:toral)?|research (?:scientist|fellow|associate)|researcher|"
    r"wissenschaftlich\w* mitarbeit\w*|wissenschaftler\w*|forscher\w*)\b", re.I,
)


def _name(value):
    # Keep corporate suffixes: a GmbH and an AG can be different employers.
    return " ".join(re.findall(r"[^\W_]+|,", (value or "").casefold().replace(".", ""), re.UNICODE))


def _site(url):
    try:
        parsed = urlsplit(url or "")
        if parsed.scheme != "https" or not parsed.hostname or parsed.username is not None:
            return None
        host = parsed.hostname.removeprefix("www.")
        if host in {"jobs.ashbyhq.com", "job-boards.greenhouse.io", "job-boards.eu.greenhouse.io", "boards.greenhouse.io", "jobs.lever.co"}:
            tenant = parsed.path.strip("/").partition("/")[0]
            return f"{host}/{tenant}" if tenant else None
        return host
    except ValueError:
        return None


@cache
def _country_index(country):
    """Keep each source on file for a name; a provincial listing may coexist with national history."""
    employers = json.loads((_CATALOG_DIR / f"{country}.json").read_text(encoding="utf-8"))["employers"]
    direct, affiliates = {}, {}
    for employer in employers:
        direct.setdefault(_name(employer["legal_name"]), []).append(employer)
        for affiliate in employer.get("affiliates", []):
            sites = {domain.lower().removeprefix("www.") for domain in affiliate["domains"]}
            careers_site = _site(affiliate.get("careers_url"))
            if careers_site:
                sites.add(careers_site)
            # An employer-published vacancy can also verify its own tenant on a shared ATS.
            source_site = _site(employer["source_url"])
            if source_site and "/" in source_site:
                sites.add(source_site)
            for site in sites:
                affiliates.setdefault((_name(affiliate["brand"]), site), []).append((employer, affiliate))
    for filename in _ACTIVE_BULK_FILES.get(country, ()):
        bulk_path = _CATALOG_DIR / "bulk" / filename
        try:
            bulk = json.loads(bulk_path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            # The Windows installer omits the German bulk register.
            if country == "DE":
                continue
            raise
        for name, source_index, *metadata in bulk["employers"]:
            source = bulk["sources"][source_index]
            employer = {
                "legal_name": name, "source_url": source["url"], "evidence_date": source["date"],
                "evidence_summary": source["summary"], "evidence_kind": source["kind"],
                "province_code": source.get("province_code"), **(metadata[0] if metadata else {}),
            }
            direct.setdefault(_name(name), []).append(employer)
    return direct, affiliates


def _in_scope(employer, record):
    location = _location_value_text(record.get("location"))
    required_phrases = employer.get("required_posting_phrases")
    if required_phrases:
        description = " ".join(strip_html(record.get("description_text") or "").casefold().split())
        if not all(phrase.casefold() in description for phrase in required_phrases):
            return False
    province = employer.get("province_code")
    if province:
        parts = {part.strip().casefold().replace(".", "") for part in re.split(r"[,()]", location)}
        return bool(_PROVINCES[province].intersection(parts)) and classify_location_country(location, "CA") == "MATCH"
    if employer.get("evidence_kind") == "research_host" or employer.get("research_only"):
        if employer.get("valid_until") and employer["valid_until"] < date.today().isoformat():
            return False
        description = record.get("description_text") or ""
        addresses = employer.get("required_sites")
        if addresses is not None and not any(
            re.search(r"(?<!\w)" + re.escape(address) + r"(?!\w)", location + " " + description, re.I)
            for address in addresses
        ):
            return False
        return bool(_RESEARCH_TITLE.search(record.get("title") or "") or
                    re.search(r"(?:§|section)\s*18d\b|aufnahmevereinbarung|research hosting agreement", description, re.I))
    return True


def _best_evidence(candidates):
    # Prefer a scoped designation/policy, then the most recent evidence of that quality.
    # The curated entry is first when it shares a source and date with the bulk list.
    return max(candidates, key=lambda item: (item.get("evidence_kind") != "historical", item["evidence_date"]))


def _match(record, country):
    direct, affiliates = _country_index(country)
    legal = _name(record.get("legal_employer_name"))
    brand = _name(record.get("company"))
    source = record.get("source") or {}
    # Legacy collectors copied the display name into legal_employer_name when it was missing.
    provided = source.get("legal_employer_name_provided", bool(legal and legal != brand))
    # The Commonwealth, NSW and WA each use this exact department name.
    # The FOI lists do not identify the jurisdiction of an unqualified name.
    if country == "AU" and legal == "department of education":
        return None
    if provided and legal in direct and record.get("posting_status") == "OPEN":
        candidates = [item for item in direct[legal] if _in_scope(item, record)]
        if candidates:
            return _best_evidence(candidates), None
    if legal and legal != brand:
        return None
    matches = affiliates.get((brand, _site(record.get("exact_apply_url"))), ())
    if len(matches) == 1 and _in_scope(matches[0][0], record):
        employer, affiliate = matches[0]
        candidates = [item for item in direct[_name(employer["legal_name"])] if _in_scope(item, record)]
        return _best_evidence(candidates), affiliate
    return None


def _status(value):
    # Earlier records stored visa_sponsorship and offshore_hiring as strings.
    return value.get("status") if isinstance(value, dict) else value


def _current_marker(record, country, sponsorship):
    reasons = record.get("hard_disqualifiers") or []
    gates = record.get("eligibility") or {}
    posting_state = record.get("posting_status")
    awaiting_check = posting_state == "UNVERIFIED" and record.get("link_quality") == "EXACT_REQUISITION"
    if (
        record.get("track") == "GLOBAL_REMOTE" or (posting_state != "OPEN" and not awaiting_check)
        or (sponsorship.get("status") or record.get("sponsorship_status") or "UNKNOWN") != "UNKNOWN"
        or _status(sponsorship.get("visa_sponsorship")) == "DENIED"
        or _status(sponsorship.get("offshore_hiring")) == "DENIED"
        or _BLOCKERS.intersection(reasons) or _BLOCKERS.intersection(gates.get("reasons") or [])
    ):
        return None
    match = _match(record, country)
    if not match:
        return None
    employer, affiliate = match
    location_match = classify_location_country(record.get("location"), country)
    if location_match == "NO_MATCH" or (awaiting_check and location_match != "MATCH"):
        return None
    description = strip_html(record.get("description_text") or "")
    if any(pattern.search(description) for pattern in SPONSORSHIP_DENIAL_PATTERNS):
        return None
    marker = {
        "scope": "group" if affiliate else "employer", "employer_name": employer["legal_name"],
        "source_url": employer["source_url"], "summary": employer["evidence_summary"],
        "evidence_date": employer["evidence_date"], "kind": employer.get("evidence_kind", "employer_policy"),
    }
    if affiliate:
        marker["relationship_url"] = affiliate["relationship_url"]
    if employer.get("valid_until"):
        marker["summary"] += f" Recognition is listed until {employer['valid_until']}."
    if employer.get("site_note"):
        marker["summary"] += f" {employer['site_note']}"
    return marker


def with_implicit_sponsor(record):
    """Attach the current country evidence without mutating the role verdict or stored input."""
    country = record.get("country_code")
    if country not in CATALOG_COUNTRIES:
        return record
    sponsorship = record.get("sponsorship") or {}
    if not isinstance(sponsorship, dict):
        return record
    original = sponsorship.get("implicit_sponsor")
    marker = _current_marker(record, country, sponsorship)
    if marker == original:
        return record
    updated = dict(sponsorship)
    if marker:
        updated["implicit_sponsor"] = marker
    else:
        updated.pop("implicit_sponsor", None)
    return {**record, "sponsorship": updated}


if __name__ == "__main__":
    print("Country    Active names  Verified brand/employer pairs")
    for code in sorted(CATALOG_COUNTRIES):
        names, sites = _country_index(code)
        relationships = {
            (brand, _name(employer["legal_name"]))
            for (brand, _), affiliations in sites.items() for employer, _affiliate in affiliations
        }
        print(f"{code:7} {len(names):14,} {len(relationships):30,}")
