from __future__ import annotations

from pathlib import Path

import pytest

from triage_scribe.ingest.loader import load_kb


def _seed_kb(root: Path) -> None:
    (root / "playbook.md").write_text("# Brute force\nguidance", encoding="utf-8")
    (root / "iocs.txt").write_text("1.2.3.4 tor exit", encoding="utf-8")
    (root / "Offense").write_text('{"id": 1}', encoding="utf-8")
    (root / ".hidden").write_text("ignore me", encoding="utf-8")
    (root / "subdir").mkdir()
    (root / "subdir" / "nested.md").write_text("nested", encoding="utf-8")


def test_loads_files_with_correct_metadata(tmp_path: Path) -> None:
    _seed_kb(tmp_path)

    docs = load_kb(tmp_path)
    by_source = {d.source: d for d in docs}

    assert set(by_source) == {"playbook.md", "iocs.txt", "Offense"}
    assert by_source["playbook.md"].doc_type == "md"
    assert by_source["playbook.md"].text == "# Brute force\nguidance"
    assert by_source["iocs.txt"].doc_type == "txt"
    assert by_source["iocs.txt"].text == "1.2.3.4 tor exit"


def test_dotfiles_and_subdirs_are_skipped(tmp_path: Path) -> None:
    _seed_kb(tmp_path)

    sources = {d.source for d in load_kb(tmp_path)}

    assert ".hidden" not in sources
    assert "nested.md" not in sources


def test_extensionless_file_defaults_to_txt(tmp_path: Path) -> None:
    (tmp_path / "Offense").write_text("data", encoding="utf-8")

    docs = load_kb(tmp_path)

    assert docs[0].doc_type == "txt"


def test_exclude_drops_named_file(tmp_path: Path) -> None:
    _seed_kb(tmp_path)

    sources = {d.source for d in load_kb(tmp_path, exclude={"Offense"})}

    assert "Offense" not in sources
    assert "playbook.md" in sources


def test_offense_included_without_exclude(tmp_path: Path) -> None:
    _seed_kb(tmp_path)

    sources = {d.source for d in load_kb(tmp_path)}

    assert "Offense" in sources


def test_result_is_sorted_by_source(tmp_path: Path) -> None:
    for name in ("zeta.md", "alpha.md", "mid.txt"):
        (tmp_path / name).write_text("x", encoding="utf-8")

    docs = load_kb(tmp_path)

    assert [d.source for d in docs] == ["alpha.md", "mid.txt", "zeta.md"]


def test_missing_directory_raises(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        load_kb(tmp_path / "nope")


def test_path_not_a_directory_raises(tmp_path: Path) -> None:
    file_path = tmp_path / "afile.md"
    file_path.write_text("x", encoding="utf-8")

    with pytest.raises(NotADirectoryError):
        load_kb(file_path)
