"""Explicit fictional candidate for regression scenarios; never used by application startup."""
from copy import deepcopy
from pipeline.scripts.workspace_runtime import blank_profile

def engineering_candidate():
    profile = blank_profile()
    candidate = profile["candidate"]
    candidate["identity"].update(full_name="Example Candidate", current_country="IN", willing_to_relocate=True)
    candidate["technical_stack"]["coding_languages"] = ["Java", "Go", "Python"]
    candidate["technical_stack"]["architecture"] = ["Kafka", "AWS", "distributed systems", "reliability"]
    candidate["ats_screening_assertions"]["requires_visa_sponsorship"] = True
    candidate["search_preferences"]["priority_domains"] = ["Platform"]
    candidate["employment"]["target_levels"] = ["SDE_I", "SDE_II", "SENIOR", "STAFF", "PRINCIPAL"]
    return deepcopy(profile)
