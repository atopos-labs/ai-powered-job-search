"""Markets selectable for job discovery and tracking."""

_SPONSORSHIP_NOTE = "Work authorization and sponsorship depend on the individual posting."

COUNTRY_MARKETS = {
    code: {"name": name, "flag": flag, "visa_type": visa_type, "description": _SPONSORSHIP_NOTE}
    for code, name, flag, visa_type in (
        ("UK", "United Kingdom", "🇬🇧", "Skilled Worker visa"),
        ("CA", "Canada", "🇨🇦", "Global Talent Stream / LMIA"),
        ("DE", "Germany", "🇩🇪", "EU Blue Card"),
        ("NL", "Netherlands", "🇳🇱", "Highly Skilled Migrant"),
        ("IE", "Ireland", "🇮🇪", "Critical Skills Employment Permit"),
        ("AU", "Australia", "🇦🇺", "Skills in Demand visa"),
        ("AT", "Austria", "🇦🇹", "Work authorization"),
        ("EE", "Estonia", "🇪🇪", "Work authorization"),
        ("FR", "France", "🇫🇷", "Work authorization"),
        ("IT", "Italy", "🇮🇹", "Work authorization"),
        ("JP", "Japan", "🇯🇵", "Work authorization"),
        ("LV", "Latvia", "🇱🇻", "Work authorization"),
        ("LU", "Luxembourg", "🇱🇺", "Work authorization"),
        ("PL", "Poland", "🇵🇱", "Work authorization"),
        ("SG", "Singapore", "🇸🇬", "Work authorization"),
        ("ZA", "South Africa", "🇿🇦", "Work authorization"),
        ("ES", "Spain", "🇪🇸", "Work authorization"),
        ("SE", "Sweden", "🇸🇪", "Work authorization"),
        ("CH", "Switzerland", "🇨🇭", "Work authorization"),
        ("TH", "Thailand", "🇹🇭", "Work authorization"),
        ("AE", "United Arab Emirates", "🇦🇪", "Work authorization"),
    )
}

MARKETS = {
    **COUNTRY_MARKETS,
    "REMOTE": {
        "name": "Global Remote",
        "flag": "🌐",
        "visa_type": "Remote employment / contract",
        "description": "Remote roles evaluated against your configured residence and authorization.",
    },
}
