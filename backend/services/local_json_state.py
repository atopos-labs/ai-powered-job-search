"""Read local state without converting corrupt data into an empty collection."""

from pathlib import Path
from typing import Any

from backend.repositories.job_repository import RepositoryStateError
from pipeline.scripts.job_pipeline import read_json


def read_collection(path: Path, key: str, kind: type, label: str) -> Any:
    if not path.exists():
        return kind()
    try:
        value = read_json(path)
        collection = value.get(key) if isinstance(value, dict) else None
        items = collection.values() if isinstance(collection, dict) else collection
        if not isinstance(collection, kind) or any(not isinstance(item, dict) for item in items):
            raise ValueError("Invalid local state collection")
        return collection
    except Exception as exc:
        raise RepositoryStateError(label) from exc
