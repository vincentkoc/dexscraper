"""Validate release distributions and reconcile publication without overwriting files."""

import argparse
from email.parser import BytesParser
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import tarfile
import time
import tomllib
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import urlopen
import zipfile

from packaging.version import Version


def artifacts(directory: Path, version: str) -> dict[str, str]:
    """Require exactly one wheel and sdist with matching embedded metadata."""
    expected = {
        f"dexscraper-{version}-py3-none-any.whl",
        f"dexscraper-{version}.tar.gz",
    }
    files = {path.name for path in directory.iterdir()}
    if files != expected:
        raise ValueError(f"Unexpected distribution files: {files ^ expected}")
    requires_python = tomllib.loads(Path("pyproject.toml").read_text())["project"][
        "requires-python"
    ]
    hashes = {}
    for name in sorted(files):
        path = directory / name
        if name.endswith(".whl"):
            with zipfile.ZipFile(path) as archive:
                metadata = archive.read(f"dexscraper-{version}.dist-info/METADATA")
                if "dexscraper/__init__.py" not in archive.namelist():
                    raise ValueError("Wheel is missing the package")
        else:
            with tarfile.open(path) as archive:
                member = archive.extractfile(f"dexscraper-{version}/PKG-INFO")
                if member is None:
                    raise ValueError("Source distribution is missing metadata")
                metadata = member.read()
                archive.getmember(f"dexscraper-{version}/dexscraper/__init__.py")
        fields = BytesParser().parsebytes(metadata)
        for key, value in {
            "Name": "dexscraper",
            "Version": version,
            "Requires-Python": requires_python,
        }.items():
            if fields[key] != value:
                raise ValueError(
                    f"{name}: {key} is {fields[key]!r}, expected {value!r}"
                )
        hashes[name] = hashlib.sha256(path.read_bytes()).hexdigest()
    return hashes


def pypi_missing(version: str, hashes: dict[str, str]) -> list[str]:
    """Accept only absent files or identical, non-yanked files on PyPI."""
    try:
        with urlopen(
            f"https://pypi.org/pypi/dexscraper/{version}/json", timeout=30
        ) as response:
            data = json.load(response)
    except HTTPError as error:
        if error.code == 404:
            return list(hashes)
        raise
    remote = {item["filename"]: item for item in data["urls"]}
    if set(remote) - hashes.keys():
        raise ValueError("PyPI contains unexpected release files")
    for name, item in remote.items():
        if item["yanked"] or item["digests"]["sha256"] != hashes[name]:
            raise ValueError(f"PyPI file is yanked or differs: {name}")
    return sorted(hashes.keys() - remote.keys())


def gh(*args: str) -> str:
    return subprocess.check_output(["gh", *args], text=True).strip()


def github_release(
    tag: str, commit: str, directory: Path, hashes: dict[str, str]
) -> None:
    """Upload missing assets to a draft, then publish; never clobber assets."""
    repo = gh("repo", "view", "--json", "nameWithOwner", "--jq", ".nameWithOwner")
    notes = Path("release-notes.md").read_text().strip()
    prerelease = Version(tag[1:]).is_prerelease

    def matching_releases() -> list[dict]:
        # List includes drafts. A failed API call must not be treated as absence.
        pages = json.loads(gh("api", "--paginate", "--slurp", f"repos/{repo}/releases"))
        matches = [item for page in pages for item in page if item["tag_name"] == tag]
        if len(matches) > 1:
            raise ValueError("Multiple GitHub releases match the tag")
        return matches

    matches = matching_releases()
    if not matches:
        # Preserve the existing-tag requirement; the API must not create a tag.
        gh("api", f"repos/{repo}/git/ref/tags/{tag}")
        release = json.loads(
            gh(
                "api",
                "--method",
                "POST",
                f"repos/{repo}/releases",
                "-f",
                f"tag_name={tag}",
                "-f",
                f"target_commitish={commit}",
                "-f",
                f"name=DexScraper {tag}",
                "-F",
                "draft=true",
                "-F",
                f"prerelease={str(prerelease).lower()}",
                "-F",
                "body=@release-notes.md",
            )
        )
        # The list endpoint can lag creation. Use the authoritative response ID.
        if (
            type(release.get("id")) is not int
            or release["id"] <= 0
            or release.get("tag_name") != tag
            or release.get("target_commitish") != commit
            or release.get("draft") is not True
            or release.get("prerelease") != prerelease
            or (release.get("body") or "").strip() != notes
            or release.get("assets") != []
        ):
            raise ValueError("Created GitHub draft response could not be verified")
    else:
        release = matches[0]
    if type(release.get("id")) is not int or release["id"] <= 0:
        raise ValueError("Invalid GitHub release ID")
    release_path = f"repos/{repo}/releases/{release['id']}"
    upload_url = f"https://uploads.github.com/{release_path}/assets"
    if release.get("upload_url") != upload_url + "{?name,label}":
        raise ValueError("Unexpected GitHub release upload URL")
    remote = {asset["name"]: asset for asset in release["assets"]}
    if set(remote) - hashes.keys():
        raise ValueError("GitHub release contains unexpected assets")
    for name, asset in remote.items():
        # Verify actual bytes, including assets uploaded before API digest support.
        data = subprocess.check_output(
            [
                "gh",
                "api",
                "-H",
                "Accept: application/octet-stream",
                f"repos/{repo}/releases/assets/{asset['id']}",
            ]
        )
        if hashlib.sha256(data).hexdigest() != hashes[name]:
            raise ValueError(f"GitHub asset differs: {name}")
    missing = sorted(hashes.keys() - remote.keys())
    if not release["draft"]:
        if missing:
            raise ValueError(
                "Published GitHub release is incomplete; manual review required"
            )
        if release["body"].strip() != notes or release["prerelease"] != prerelease:
            raise ValueError(
                "Published GitHub release notes or prerelease state differ"
            )
        print(f"GitHub release already matches: {release['html_url']}")
        return
    for name in missing:
        gh(
            "api",
            "--method",
            "POST",
            upload_url + "?" + urlencode({"name": name}),
            "-H",
            "Content-Type: application/octet-stream",
            "--input",
            str(directory / name),
        )
    # Re-read hashes before the final visibility change.
    assets = json.loads(gh("api", f"{release_path}/assets"))
    if {asset["name"]: asset.get("digest") for asset in assets} != {
        name: f"sha256:{digest}" for name, digest in hashes.items()
    }:
        raise ValueError("Uploaded GitHub asset digests do not match")
    gh(
        "api",
        "--method",
        "PATCH",
        release_path,
        "-f",
        f"tag_name={tag}",
        "-F",
        "body=@release-notes.md",
        "-F",
        f"prerelease={str(prerelease).lower()}",
    )
    draft = json.loads(gh("api", release_path))
    if (
        draft.get("id") != release["id"]
        or draft.get("tag_name") != tag
        or not draft["draft"]
        or draft["body"].strip() != notes
        or draft["prerelease"] != prerelease
    ):
        raise ValueError("Prepared GitHub draft notes or prerelease state differ")
    gh(
        "api",
        "--method",
        "PATCH",
        release_path,
        "-f",
        f"tag_name={tag}",
        "-F",
        "draft=false",
    )
    published = json.loads(gh("api", release_path))
    if (
        published.get("id") != release["id"]
        or published.get("tag_name") != tag
        or published["draft"]
        or published["body"].strip() != notes
        or published["prerelease"] != prerelease
    ):
        raise ValueError("Promoted GitHub release state could not be verified")
    print(f"Published GitHub release: {release['html_url']}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "command", choices=["check", "pypi-prepare", "pypi-verify", "github"]
    )
    parser.add_argument("tag")
    parser.add_argument("--dist", type=Path, default=Path("dist"))
    parser.add_argument("--commit")
    args = parser.parse_args()
    version = Version(args.tag.removeprefix("v"))
    if not args.tag.startswith("v") or version.is_devrelease or version.local:
        raise ValueError("Release requires a non-development version tag")
    hashes = artifacts(args.dist, str(version))
    if args.command == "check":
        print(json.dumps(hashes, indent=2))
    elif args.command == "pypi-prepare":
        missing = pypi_missing(str(version), hashes)
        pending = Path("pending-dist")
        pending.mkdir(exist_ok=False)
        for name in missing:
            shutil.copyfile(args.dist / name, pending / name)
        print(f"{len(missing)} distribution(s) require publication")
        import os

        with Path(os.environ["GITHUB_OUTPUT"]).open("a") as output:
            output.write(f"pending={'true' if missing else 'false'}\n")
    else:
        for attempt in range(12):
            missing = pypi_missing(str(version), hashes)
            if not missing:
                break
            if attempt == 11:
                raise ValueError(f"PyPI publication remains incomplete: {missing}")
            time.sleep(5)
        print(f"PyPI {version}: exact non-yanked artifact hashes verified")
        if args.command == "github":
            if not args.commit:
                raise ValueError(
                    "GitHub publication requires the verified source commit"
                )
            github_release(args.tag, args.commit, args.dist, hashes)


if __name__ == "__main__":
    main()
