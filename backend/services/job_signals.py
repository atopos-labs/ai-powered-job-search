"""One signal classification for pipeline filtering, ordering and badges."""

SIGNAL_PRIORITY = {
    "ROLE_CONFIRMED": 0, "B2B_CONFIRMED": 0, "EOR_CONFIRMED": 0,
    "DIRECT_EMPLOYMENT_CONFIRMED": 0, "PLATFORM_CONTRACT_CONFIRMED": 0,
    "EMPLOYER_CAPABLE": 1, "SPONSOR_AFFILIATE": 2, "HISTORICAL_PRECEDENT": 2,
    "UNKNOWN": 3, "ENGAGEMENT_UNKNOWN": 3, "NO_SPONSORSHIP": 4, "VISA_CONFLICT": 5,
}
SIGNAL_PATTERN = "^(ALL|" + "|".join(SIGNAL_PRIORITY) + ")$"


def job_signal(record):
    remote = record.get("track") == "GLOBAL_REMOTE" or str(record.get("country_code") or "").upper() == "REMOTE"
    if remote:
        value = str((record.get("engagement") or {}).get("status") or "ENGAGEMENT_UNKNOWN").upper()
        return value if value in SIGNAL_PRIORITY and value.endswith("CONFIRMED") else "ENGAGEMENT_UNKNOWN"
    sponsorship = record.get("sponsorship") or {}
    value = str(sponsorship.get("status") or record.get("sponsorship_status") or "UNKNOWN").upper()
    reasons = record.get("hard_disqualifiers") or (record.get("eligibility") or {}).get("hard_disqualifiers") or []
    if value == "ROLE_CONFIRMED" and "EXPLICIT_NO_SPONSORSHIP" in reasons:
        return "VISA_CONFLICT"
    if value == "UNKNOWN" and sponsorship.get("sponsor_affiliate"):
        return "SPONSOR_AFFILIATE"
    if value == "UNKNOWN":
        implicit = sponsorship.get("implicit_sponsor") or {}
        if implicit.get("kind") == "historical":
            return "HISTORICAL_PRECEDENT"
        scope = implicit.get("scope")
        return {"employer": "EMPLOYER_CAPABLE", "group": "SPONSOR_AFFILIATE"}.get(scope, "UNKNOWN")
    return value if value in SIGNAL_PRIORITY else "UNKNOWN"
