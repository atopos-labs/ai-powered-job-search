"""Build the Chrome extension ZIP for unpacked installation or Web Store upload."""

from __future__ import annotations

import argparse
import hashlib
from pathlib import Path
from tempfile import NamedTemporaryFile

from backend.services.extension_package import EXTENSION_DIR, build_extension_zip


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, default=EXTENSION_DIR.parent / "dist")
    parser.add_argument("--chrome-store", action="store_true", help="Build the upload ZIP without the unpacked extension key")
    args = parser.parse_args()
    try:
        name, content = build_extension_zip(chrome_store=args.chrome_store)
        args.output_dir.mkdir(parents=True, exist_ok=True)
        target = args.output_dir / name
        temporary_path = None
        try:
            with NamedTemporaryFile(dir=args.output_dir, suffix=".tmp", delete=False) as handle:
                temporary_path = Path(handle.name)
                handle.write(content)
            temporary_path.replace(target)
        finally:
            if temporary_path is not None:
                temporary_path.unlink(missing_ok=True)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))

    print(target.resolve())
    print(f"SHA-256 {hashlib.sha256(content).hexdigest()}")


if __name__ == "__main__":
    main()
