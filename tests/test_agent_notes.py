"""Agent Notes keep the format .agents/notes/README.md gives them: one note per feature,
each decision with its status and the sections that status needs, and links that
resolve."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
NOTES = ROOT / ".agents" / "notes"
SECTIONS = {
    "proposed": ("Problem", "Proposal", "Alternatives considered", "Acceptance criteria",
                 "Risks"),
    "implemented": ("Problem", "Decision", "Alternatives considered", "Consequences"),
    "rejected": ("Problem", "Alternatives considered"),
}
NOT_IN_IMPLEMENTED = ("Proposal", "Acceptance criteria", "Risks", "Plan",
                      "Implementation plan")
LINK = re.compile(r"\[[^\]]*\]\(([^)\s]+)\)")


def feature_notes() -> list[Path]:
    return sorted(p for p in NOTES.glob("*.md") if p != NOTES / "README.md")


def decisions(text: str) -> list[tuple[str, list[str]]]:
    """Each `##` section: its title and its lines."""
    found: list[tuple[str, list[str]]] = []
    for line in re.sub(r"```.*?```", "", text, flags=re.DOTALL).splitlines():
        if line.startswith("## "):
            found.append((line[3:].strip(), []))
        elif found:
            found[-1][1].append(line)
    return found


@pytest.mark.parametrize("note", feature_notes(), ids=lambda p: p.name)
def test_a_feature_note_has_a_title_and_decisions(note: Path) -> None:
    assert re.fullmatch(r"[a-z0-9-]+\.md", note.name)
    text = note.read_text()
    assert re.match(r"# [^#\s]", text), "no title"
    assert decisions(text), "no decision"


@pytest.mark.parametrize("decision", [
    pytest.param(d, id=f"{note.name}#{d[0]}")
    for note in feature_notes() for d in decisions(note.read_text())])
def test_a_decision_has_its_status_and_sections(decision: tuple[str, list[str]]) -> None:
    _, lines = decision
    first = next((line for line in lines if line.strip()), "")
    status = re.fullmatch(r"Status: (\w+) — (.+)", first)
    assert status and status.group(1) in SECTIONS, "no status line first"
    found = [line[4:].strip() for line in lines if line.startswith("### ")]
    assert [h for h in found if h in SECTIONS[status.group(1)]] == list(
        SECTIONS[status.group(1)])
    if status.group(1) == "implemented":
        assert not set(found) & set(NOT_IN_IMPLEMENTED)


def documents() -> list[Path]:
    return sorted([*(ROOT / ".agents").rglob("*.md"), *(ROOT / "docs").rglob("*.md"),
                   *ROOT.glob("*.md")])


def anchors(document: Path) -> set[str]:
    """The anchors GitHub gives the document's headings: lower case, punctuation out,
    spaces as hyphens, a repeated one numbered."""
    text = re.sub(r"```.*?```", "", document.read_text(), flags=re.DOTALL)
    found: set[str] = set()
    for line in text.splitlines():
        if heading := re.match(r"#{1,6} +(.+?) *#*$", line):
            slug = re.sub(r"[^\w\- ]", "", heading.group(1).lower()).replace(" ", "-")
            name, n = slug, 0
            while name in found:
                n += 1
                name = f"{slug}-{n}"
            found.add(name)
    return found


@pytest.mark.parametrize("document", documents(), ids=lambda p: str(p.relative_to(ROOT)))
def test_every_relative_link_resolves(document: Path) -> None:
    # Examples in code: blocks first, or a fence would read as an empty span.
    text = re.sub(r"```.*?```", "", document.read_text(), flags=re.DOTALL)
    text = re.sub(r"`[^`\n]*`", "", text)
    broken = []
    for target in LINK.findall(text):
        path, _, anchor = target.partition("#")
        if re.match(r"[a-z]+:", path):
            continue
        linked = document.parent / path if path else document
        if not linked.exists() or (anchor and linked.suffix == ".md"
                                   and anchor not in anchors(linked)):
            broken.append(target)
    assert not broken


NOTE_PATH = re.compile(r"\.agents/notes/([\w/-]+\.md)(?:#([\w-]+))?")


def code() -> list[Path]:
    return sorted([*(ROOT / "src").rglob("*.py"), *(ROOT / "src").rglob("*.js"),
                   *(ROOT / "tests").rglob("*.py"), ROOT / "pyproject.toml"])


@pytest.mark.parametrize("file", code(), ids=lambda p: str(p.relative_to(ROOT)))
def test_every_note_named_in_code_exists(file: Path) -> None:
    broken = [match.group(0) for match in NOTE_PATH.finditer(file.read_text())
              if not (NOTES / match.group(1)).exists()
              or (match.group(2) and match.group(2) not in anchors(NOTES / match.group(1)))]
    assert not broken
