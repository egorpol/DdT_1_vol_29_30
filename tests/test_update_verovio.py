from __future__ import annotations

import base64
import hashlib
import importlib.util
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def load_module():
    spec = importlib.util.spec_from_file_location("ddt_update_verovio", ROOT / "scripts/update_verovio.py")
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


def test_resolve_release_computes_exact_sri():
    mod = load_module()
    bundle = b"/* verovio wasm loader */" * 100
    expected_sri = "sha384-" + base64.b64encode(hashlib.sha384(bundle).digest()).decode("ascii")

    def fake_fetch(url: str) -> bytes:
        if url == mod.NPM_LATEST_URL:
            return json.dumps({"version": "6.5.0"}).encode()
        if url == mod.PYPI_JSON_URL:
            return json.dumps({"info": {"version": "6.5.0"}, "releases": {"6.5.0": []}}).encode()
        if url == mod.JSDELIVR_TEMPLATE.format(version="6.5.0"):
            return bundle
        raise AssertionError(f"unexpected URL {url}")

    rel = mod.resolve_release(fetcher=fake_fetch)
    assert rel.version == "6.5.0"
    assert rel.sri == expected_sri
    assert rel.pypi_has_version is True


def test_parse_verovio_options_from_repo_viewer():
    mod = load_module()
    viewer_js = (ROOT / "site/viewer.js").read_text(encoding="utf-8")
    opts = mod.parse_verovio_options(viewer_js)
    assert opts["breaks"] == "encoded"
    assert opts["condense"] == "none"
    assert opts["pageWidth"] >= 2600
    assert opts["pageMarginLeft"] >= 100
    assert opts["adjustPageHeight"] is True


def test_viewer_and_requirements_stay_in_sync_in_this_repo():
    mod = load_module()
    viewer_ver, viewer_sri = mod.parse_viewer_pin((ROOT / "site/viewer.js").read_text(encoding="utf-8"))
    req_ver = mod.parse_requirements_pin((ROOT / "requirements.txt").read_text(encoding="utf-8"))
    assert viewer_ver is not None
    assert viewer_sri is not None and viewer_sri.startswith("sha384-")
    assert viewer_ver == req_ver


def test_apply_to_repo_and_discovery(tmp_path: Path):
    mod = load_module()
    repo_a = tmp_path / "corpus_a"
    (repo_a / "site").mkdir(parents=True)
    (repo_a / "site/viewer.js").write_text(
        "const VEROVIO_URL = 'https://cdn.jsdelivr.net/npm/verovio@6.3.0/dist/verovio-toolkit-wasm.js';\n"
        "const VEROVIO_SRI = 'sha384-OLDHASH=';\n",
        encoding="utf-8",
    )
    (repo_a / "requirements.txt").write_text("camat==0.2.7\nverovio==6.3.0\n", encoding="utf-8")

    # Non-viewer directory should be ignored by discover_local_corpora.
    other = tmp_path / "not_a_corpus"
    other.mkdir()

    discovered = mod.discover_local_corpora(tmp_path)
    assert discovered == [repo_a.resolve()]

    rel = mod.ReleaseInfo(
        version="6.4.1",
        url=mod.JSDELIVR_TEMPLATE.format(version="6.4.1"),
        sri="sha384-NEWHASH==",
        npm_version="6.4.1",
        pypi_version="6.4.1",
        pypi_has_version=True,
    )

    before = mod.inspect_local_repo(repo_a, rel)
    assert not before.up_to_date
    assert len(before.reasons) == 3

    changed_dry = mod.apply_to_repo(repo_a, rel, dry_run=True)
    assert len(changed_dry) == 2
    assert mod.parse_viewer_pin((repo_a / "site/viewer.js").read_text(encoding="utf-8"))[0] == "6.3.0"

    changed = mod.apply_to_repo(repo_a, rel, dry_run=False)
    assert len(changed) == 2
    after = mod.inspect_local_repo(repo_a, rel)
    assert after.up_to_date
    assert after.viewer_version == "6.4.1"
    assert after.viewer_sri == "sha384-NEWHASH=="
    assert after.requirements_version == "6.4.1"


def test_apply_leaves_requirements_alone_when_pypi_lacks_version(tmp_path: Path):
    mod = load_module()
    repo = tmp_path / "corpus_b"
    (repo / "site").mkdir(parents=True)
    (repo / "site/viewer.js").write_text(
        "const VEROVIO_URL = 'https://cdn.jsdelivr.net/npm/verovio@6.3.0/dist/verovio-toolkit-wasm.js';\n"
        "const VEROVIO_SRI = 'sha384-OLD=';\n",
        encoding="utf-8",
    )
    (repo / "requirements.txt").write_text("verovio==6.3.0\n", encoding="utf-8")
    rel = mod.ReleaseInfo(
        version="6.5.0",
        url=mod.JSDELIVR_TEMPLATE.format(version="6.5.0"),
        sri="sha384-NEW==",
        npm_version="6.5.0",
        pypi_version="6.4.1",
        pypi_has_version=False,
    )
    changed = mod.apply_to_repo(repo, rel)
    assert changed == [str(repo / "site/viewer.js")]
    assert mod.parse_requirements_pin((repo / "requirements.txt").read_text(encoding="utf-8")) == "6.3.0"
