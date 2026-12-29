"""Offline publication guards: validate bytes and reconcile partial releases."""

import hashlib
import importlib.util
import io
import json
from pathlib import Path
import tarfile
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlsplit
import zipfile

import pytest

_SPEC = importlib.util.spec_from_file_location(
    "release", Path(__file__).parents[1] / "scripts" / "release.py"
)
assert _SPEC is not None and _SPEC.loader is not None
release = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(release)


def make_distributions(directory, *, version="2.0.0", requires_python=">=3.11"):
    metadata = (
        f"Metadata-Version: 2.1\nName: dexscraper\nVersion: {version}\n"
        f"Requires-Python: {requires_python}\n"
    ).encode()
    with zipfile.ZipFile(
        directory / "dexscraper-2.0.0-py3-none-any.whl", "w"
    ) as archive:
        archive.writestr("dexscraper-2.0.0.dist-info/METADATA", metadata)
        archive.writestr("dexscraper/__init__.py", "")
    with tarfile.open(directory / "dexscraper-2.0.0.tar.gz", "w:gz") as archive:
        for name, data in {
            "dexscraper-2.0.0/PKG-INFO": metadata,
            "dexscraper-2.0.0/dexscraper/__init__.py": b"",
        }.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            archive.addfile(info, io.BytesIO(data))


def test_distribution_metadata_and_hashes(tmp_path):
    make_distributions(tmp_path)
    hashes = release.artifacts(tmp_path, "2.0.0")
    assert len(hashes) == 2
    assert all(len(value) == 64 for value in hashes.values())


@pytest.mark.parametrize(
    "changes", [{"version": "1.1.0"}, {"requires_python": ">=3.9"}]
)
def test_distribution_metadata_mismatch_is_rejected(tmp_path, changes):
    make_distributions(tmp_path, **changes)
    with pytest.raises(ValueError, match="expected"):
        release.artifacts(tmp_path, "2.0.0")


def test_extra_distribution_is_rejected(tmp_path):
    make_distributions(tmp_path)
    (tmp_path / "unexpected.whl").touch()
    with pytest.raises(ValueError, match="Unexpected distribution"):
        release.artifacts(tmp_path, "2.0.0")


def pypi_response(monkeypatch, files):
    data = {"urls": files}
    monkeypatch.setattr(
        release, "urlopen", lambda *a, **kw: io.BytesIO(json.dumps(data).encode())
    )


def test_pypi_partial_upload_only_selects_missing_files(monkeypatch):
    pypi_response(
        monkeypatch,
        [{"filename": "wheel", "yanked": False, "digests": {"sha256": "abc"}}],
    )
    assert release.pypi_missing("2.0.0", {"wheel": "abc", "sdist": "def"}) == ["sdist"]
    assert release.pypi_missing("2.0.0", {"wheel": "abc"}) == []


@pytest.mark.parametrize("yanked,digest", [(True, "abc"), (False, "different")])
def test_pypi_conflicting_or_yanked_files_stop_publication(monkeypatch, yanked, digest):
    pypi_response(
        monkeypatch,
        [{"filename": "wheel", "yanked": yanked, "digests": {"sha256": digest}}],
    )
    with pytest.raises(ValueError, match="yanked or differs"):
        release.pypi_missing("2.0.0", {"wheel": "abc"})


def test_pypi_unexpected_file_stops_publication(monkeypatch):
    pypi_response(monkeypatch, [{"filename": "unexpected"}])
    with pytest.raises(ValueError, match="unexpected"):
        release.pypi_missing("2.0.0", {"wheel": "abc"})


@pytest.mark.parametrize("status", [404, 403, 500])
def test_only_pypi_not_found_means_unpublished(monkeypatch, status):
    def fail(*args, **kwargs):
        raise HTTPError("https://pypi.org", status, "fixture", {}, None)

    monkeypatch.setattr(release, "urlopen", fail)
    if status == 404:
        assert release.pypi_missing("2.0.0", {"wheel": "abc"}) == ["wheel"]
    else:
        with pytest.raises(HTTPError):
            release.pypi_missing("2.0.0", {"wheel": "abc"})


@pytest.fixture
def github_service(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "release-notes.md").write_text("Canonical release notes\n")
    files = {"wheel": b"wheel", "sdist": b"sdist"}
    hashes = {name: hashlib.sha256(data).hexdigest() for name, data in files.items()}
    for name, data in files.items():
        (tmp_path / name).write_bytes(data)
    state = {
        "release": None,
        "mutations": [],
        "hide_in_list": False,
        "list_calls": 0,
        "create_changes": {},
    }

    def create_release():
        assert state["release"] is None
        state["release"] = {
            "id": 7,
            "tag_name": "v2.0.0",
            "target_commitish": "a" * 40,
            "upload_url": "https://uploads.github.com/repos/example/project/releases/7/assets{?name,label}",
            "draft": True,
            "assets": [],
            "body": "Canonical release notes",
            "prerelease": False,
            "html_url": "https://github.com/example/project/releases/tag/v2.0.0",
            **state["create_changes"],
        }
        return state["release"]

    def fake_gh(*args):
        assert args[0] != "release", (
            "Tag-based release commands reintroduce lookup races"
        )
        if args[0] == "repo":
            return "example/project"
        if "--paginate" in args:
            state["list_calls"] += 1
            visible = state["release"] and not state["hide_in_list"]
            return json.dumps([[state["release"]] if visible else []])
        if args[:3] == ("api", "--method", "POST"):
            state["mutations"].append(args)
            if args[3] == "repos/example/project/releases":
                assert "draft=true" in args and "body=@release-notes.md" in args
                return json.dumps(create_release())
            parsed = urlsplit(args[3])
            assert parsed.scheme == "https" and parsed.netloc == "uploads.github.com"
            assert parsed.path == "/repos/example/project/releases/7/assets"
            name = parse_qs(parsed.query)["name"][0]
            assert "Content-Type: application/octet-stream" in args
            path = Path(args[args.index("--input") + 1])
            assert path.name == name and path.read_bytes() == files[name]
            state["release"]["assets"].append(
                {"id": name, "name": name, "digest": f"sha256:{hashes[name]}"}
            )
            return json.dumps(state["release"]["assets"][-1])
        if args[:3] == ("api", "--method", "PATCH"):
            assert args[3] == "repos/example/project/releases/7"
            assert "tag_name=v2.0.0" in args
            state["mutations"].append(args)
            if "draft=false" in args:
                state["release"]["draft"] = False
            else:
                assert "body=@release-notes.md" in args
                state["release"]["body"] = "Canonical release notes"
                state["release"]["prerelease"] = False
            return json.dumps(state["release"])
        assert args[0] == "api"
        if "/git/ref/tags/" in args[-1]:
            assert state["release"] is None
            return json.dumps({"ref": "refs/tags/v2.0.0"})
        assert "/tags/" not in args[-1]
        assert args[-1] in {
            "repos/example/project/releases/7",
            "repos/example/project/releases/7/assets",
        }
        if args[-1].endswith("/assets"):
            return json.dumps(state["release"]["assets"])
        return json.dumps(state["release"])

    monkeypatch.setattr(release, "gh", fake_gh)
    monkeypatch.setattr(
        release.subprocess,
        "check_output",
        lambda args: files[args[-1].rsplit("/", 1)[1]],
    )
    state["create"] = create_release
    return state, fake_gh, hashes, tmp_path


@pytest.mark.parametrize("hide_in_list", [False, True])
def test_github_created_draft_uses_response_even_if_listing_lags(
    github_service, hide_in_list
):
    state, _, hashes, directory = github_service
    state["hide_in_list"] = hide_in_list
    release.github_release("v2.0.0", "a" * 40, directory, hashes)
    assert state["release"]["draft"] is False
    assert len(state["release"]["assets"]) == 2
    assert state["list_calls"] == 1
    assert state["mutations"][0][:3] == ("api", "--method", "POST")
    assert state["mutations"][-1] == (
        "api",
        "--method",
        "PATCH",
        "repos/example/project/releases/7",
        "-f",
        "tag_name=v2.0.0",
        "-F",
        "draft=false",
    )


@pytest.mark.parametrize(
    "changes",
    [
        {"id": 0},
        {"id": "7"},
        {"tag_name": "v1.1.0"},
        {"target_commitish": "b" * 40},
        {"draft": False},
        {"body": "Different notes"},
        {"prerelease": True},
        {"assets": [{"name": "unexpected"}]},
    ],
)
def test_github_invalid_create_response_stops_before_upload(github_service, changes):
    state, _, hashes, directory = github_service
    state["create_changes"] = changes
    with pytest.raises(ValueError, match="draft response"):
        release.github_release("v2.0.0", "a" * 40, directory, hashes)
    assert len(state["mutations"]) == 1


def test_github_partial_draft_preserves_assets_and_reconciles_notes(github_service):
    state, _, hashes, directory = github_service
    state["create"]()
    state["release"]["assets"] = [
        {"id": "wheel", "name": "wheel", "digest": f"sha256:{hashes['wheel']}"}
    ]
    state["release"]["body"] = "Stale draft notes"
    state["mutations"].clear()
    release.github_release("v2.0.0", "a" * 40, directory, hashes)
    uploads = [args for args in state["mutations"] if args[2] == "POST"]
    assert len(uploads) == 1
    assert (
        uploads[0][3]
        == "https://uploads.github.com/repos/example/project/releases/7/assets?name=sdist"
    )
    assert uploads[0][-2:] == ("--input", str(directory / "sdist"))
    assert state["release"]["body"] == "Canonical release notes"


def test_github_mismatched_asset_stops_before_any_mutation(github_service):
    state, _, hashes, directory = github_service
    state["create"]()
    state["release"]["assets"] = [
        {"id": "wheel", "name": "wheel", "digest": f"sha256:{hashes['wheel']}"}
    ]
    state["mutations"].clear()
    with pytest.raises(ValueError, match="GitHub asset differs"):
        release.github_release(
            "v2.0.0", "a" * 40, directory, {**hashes, "wheel": "different"}
        )
    assert state["mutations"] == []


@pytest.mark.parametrize("changed", [None, "missing", "notes", "prerelease"])
def test_github_published_release_is_only_accepted_when_complete(
    github_service, changed
):
    state, _, hashes, directory = github_service
    release.github_release("v2.0.0", "a" * 40, directory, hashes)
    state["mutations"].clear()
    if changed == "missing":
        state["release"]["assets"].pop()
    elif changed == "notes":
        state["release"]["body"] = "Different notes"
    elif changed == "prerelease":
        state["release"]["prerelease"] = True
    if changed:
        with pytest.raises(ValueError, match="Published GitHub release"):
            release.github_release("v2.0.0", "a" * 40, directory, hashes)
    else:
        release.github_release("v2.0.0", "a" * 40, directory, hashes)
    assert state["mutations"] == []


@pytest.mark.parametrize(
    "url",
    [
        "http://uploads.github.com/repos/example/project/releases/7/assets{?name,label}",
        "https://uploads.github.com.evil.example/repos/example/project/releases/7/assets{?name,label}",
        "https://uploads.github.com/repos/other/project/releases/7/assets{?name,label}",
        "https://uploads.github.com/repos/example/project/releases/8/assets{?name,label}",
        "https://uploads.github.com/repos/example/project/releases/7/assets?name=overridden",
    ],
)
def test_github_rejects_untrusted_upload_url_before_credentials_are_sent(
    github_service, url
):
    state, _, hashes, directory = github_service
    state["create_changes"] = {"upload_url": url}
    with pytest.raises(ValueError, match="upload URL"):
        release.github_release("v2.0.0", "a" * 40, directory, hashes)
    assert len(state["mutations"]) == 1
