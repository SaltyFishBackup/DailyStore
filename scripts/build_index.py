"""Package UtopiaDaily extensions/themes and generate a v1 store.json index."""

from __future__ import annotations

import argparse
import datetime
import hashlib
import json
import os
import pathlib
import zipfile

ROOT_DIR = pathlib.Path(__file__).resolve().parent.parent
DEFAULT_REPO = "SaltyFishBackup/DailyStore"
DEFAULT_MAINTAINER = "SaltyFish"

SOURCES: list[tuple[str, str]] = [
    ("scraper", "scrapers"),
    ("push", "push"),
    ("newspaper_theme", "themes/newspaper"),
    ("push_theme", "themes/push"),
]

EXCLUDED_PARTS = {
    "__pycache__",
    "node_modules",
    ".venv",
    "venv",
    ".git",
    ".pytest_cache",
    ".ruff_cache",
    ".mypy_cache",
}
EXCLUDED_FILES = {".DS_Store", "Thumbs.db", "desktop.ini"}
EXCLUDED_SUFFIXES = {".pyc", ".pyo"}


def read_json(path: pathlib.Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def should_include(path: pathlib.Path, pkg_dir: pathlib.Path) -> bool:
    """Return True if a file inside a package directory belongs in the archive."""
    if not path.is_file() or path.is_symlink():
        return False
    rel_parts = path.relative_to(pkg_dir).parts
    if any(part in EXCLUDED_PARTS for part in rel_parts):
        return False
    if path.name in EXCLUDED_FILES or path.suffix in EXCLUDED_SUFFIXES:
        return False
    return True


def package_zip(pkg_dir: pathlib.Path, pkg_id: str, version: str, out_dir: pathlib.Path) -> tuple[str, str]:
    """Create `<pkg_id>-<version>.zip` with a single `<pkg_id>/` root folder."""
    out_dir.mkdir(parents=True, exist_ok=True)
    zip_name = f"{pkg_id}-{version}.zip"
    zip_path = out_dir / zip_name

    files = sorted(p for p in pkg_dir.rglob("*") if should_include(p, pkg_dir))
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for file_path in files:
            arcname = f"{pkg_id}/{file_path.relative_to(pkg_dir).as_posix()}"
            zf.write(file_path, arcname)

    sha256_hex = hashlib.sha256(zip_path.read_bytes()).hexdigest()
    return zip_name, sha256_hex


def collect_i18n(pkg_dir: pathlib.Path, manifest: dict, kind: str) -> tuple[str, str, dict[str, str], dict[str, str]]:
    """Resolve default and localized name/description from locales/*.json and manifest.json."""
    pkg_id = manifest["id"]
    prefix = "theme" if kind in ("newspaper_theme", "push_theme") else "module"
    name_key = f"{prefix}.{pkg_id}.name"
    desc_key = f"{prefix}.{pkg_id}.description"

    locales_dir = pkg_dir / "locales"
    en_locale_file = locales_dir / "en_US.json"
    en_locale = read_json(en_locale_file) if en_locale_file.exists() else {}

    default_name = en_locale.get(name_key) or manifest.get("name") or pkg_id
    default_desc = en_locale.get(desc_key) or manifest.get("description") or ""

    name_i18n: dict[str, str] = dict(manifest.get("name_i18n") or {})
    desc_i18n: dict[str, str] = dict(manifest.get("description_i18n") or {})

    if locales_dir.exists():
        for loc_file in sorted(locales_dir.glob("*.json")):
            code = loc_file.stem
            loc_data = read_json(loc_file)
            if name_key in loc_data:
                name_i18n[code] = loc_data[name_key]
            if desc_key in loc_data:
                desc_i18n[code] = loc_data[desc_key]

    return default_name, default_desc, name_i18n, desc_i18n


def build_store(mode: str, repo: str, tag: str, branch: str) -> pathlib.Path:
    """Build extension archives (if any packages exist) and write store.json."""
    if mode == "release":
        pkg_out_dir = ROOT_DIR / "dist"
        index_path = ROOT_DIR / "dist" / "store.json"
        if tag == "latest":
            download_prefix = f"https://github.com/{repo}/releases/latest/download/"
        else:
            download_prefix = f"https://github.com/{repo}/releases/download/{tag}/"
    else:
        pkg_out_dir = ROOT_DIR / "packages"
        index_path = ROOT_DIR / "store.json"
        download_prefix = f"https://raw.githubusercontent.com/{repo}/{branch}/packages/"

    items: list[dict] = []
    for default_kind, rel_root in SOURCES:
        base_dir = ROOT_DIR / rel_root
        if not base_dir.exists():
            continue

        for pkg_dir in sorted(p for p in base_dir.iterdir() if p.is_dir()):
            manifest_path = pkg_dir / "manifest.json"
            if not manifest_path.exists():
                continue

            manifest = read_json(manifest_path)
            pkg_id = manifest["id"]
            kind = manifest.get("kind") or default_kind
            version = manifest.get("version") or "0.1.0"

            zip_name, sha256_hex = package_zip(pkg_dir, pkg_id, version, pkg_out_dir)
            name, description, name_i18n, desc_i18n = collect_i18n(pkg_dir, manifest, kind)

            entry: dict = {
                "id": pkg_id,
                "kind": kind,
                "name": name,
                "description": description,
                "version": version,
                "author": manifest.get("author") or DEFAULT_MAINTAINER,
                "download_url": f"{download_prefix}{zip_name}",
                "sha256": sha256_hex,
                "homepage": f"https://github.com/{repo}/tree/{branch}/{rel_root}/{pkg_id}",
            }
            if name_i18n:
                entry["name_i18n"] = name_i18n
            if desc_i18n:
                entry["description_i18n"] = desc_i18n
            if manifest.get("min_core_version"):
                entry["min_core_version"] = manifest["min_core_version"]
            if manifest.get("runtime"):
                entry["runtime"] = manifest["runtime"]
            if manifest.get("taxonomy"):
                entry["has_taxonomy"] = True
            if manifest.get("tags"):
                entry["tags"] = manifest["tags"]
            if manifest.get("preview_url"):
                entry["preview_url"] = manifest["preview_url"]
            elif manifest.get("preview") and (pkg_dir / manifest["preview"]).is_file():
                entry["preview_url"] = (
                    f"https://raw.githubusercontent.com/{repo}/{branch}/{rel_root}/{pkg_id}/{manifest['preview']}"
                )

            items.append(entry)

    index = {
        "schema_version": 1,
        "generated_at": datetime.datetime.now(datetime.timezone.utc)
        .replace(microsecond=0)
        .isoformat()
        .replace("+00:00", "Z"),
        "repository": {
            "name": repo.split("/")[-1],
            "description": "Third-party scrapers, push channels, and themes for UtopiaDaily",
            "homepage": f"https://github.com/{repo}",
            "maintainer": DEFAULT_MAINTAINER,
        },
        "items": items,
    }

    index_path.parent.mkdir(parents=True, exist_ok=True)
    index_path.write_text(json.dumps(index, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return index_path


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Build UtopiaDaily store archives and store.json.")
    parser.add_argument(
        "--mode",
        choices=("release", "raw"),
        default="release",
        help="Output target: 'release' writes to dist/, 'raw' writes to packages/ and ./store.json.",
    )
    parser.add_argument(
        "--repo",
        default=os.environ.get("GITHUB_REPOSITORY", DEFAULT_REPO),
        help="GitHub repository in <owner>/<repo> format.",
    )
    parser.add_argument(
        "--tag",
        default=os.environ.get("GITHUB_REF_NAME", "latest"),
        help="Release tag used in download_url when --mode=release.",
    )
    parser.add_argument(
        "--branch",
        default="main",
        help="Branch name used in homepage and raw URLs.",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    tag = args.tag if args.tag.startswith("v") else "latest"
    index_path = build_store(mode=args.mode, repo=args.repo, tag=tag, branch=args.branch)
    print(f"Generated {index_path}")


if __name__ == "__main__":
    main()
