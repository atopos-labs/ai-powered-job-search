"""Deterministic data builders and scoped offline model responses."""

from contextlib import ExitStack, contextmanager
from unittest.mock import patch

from faker import Faker

MISSING = object()


class JobFactory:
    def __init__(self, seed=0):
        self.fake = Faker("en_US")
        self.fake.seed_instance(seed)

    def __call__(self, job_id=MISSING, company=MISSING, title=MISSING, **fields):
        return {"job_id": job_id if job_id is not MISSING else self.fake.uuid4(),
                "company": company if company is not MISSING else self.fake.company(),
                "title": title if title is not MISSING else self.fake.job(), **fields}


@contextmanager
def offline_jev(module):
    import jev_test_fake

    with ExitStack() as stack:
        stack.enter_context(patch.dict("os.environ", {"TYPESAFE_API_KEY": "test-key", "JEV_DISK_CACHE": "0"}))
        for name in ("SENIORITY", "FIT", "ENGAGEMENT", "BLOCKS", "FAMILY", "GEO", "SIGNALS", "LINK", "COMP", "MISC"):
            stack.enter_context(patch.dict(getattr(module, f"_JEV_{name}_CACHE"), {}, clear=True))
        stack.enter_context(patch.object(module, "_jev_disk_loaded", True))
        spy = stack.enter_context(patch.object(module, "open_url", side_effect=jev_test_fake.fake_urlopen))
        yield spy
