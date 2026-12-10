"""docs/support-matrix.md is generated from capabilities.py: it must be up to date."""

import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def test_support_matrix_is_up_to_date() -> None:
    spec = importlib.util.spec_from_file_location("gen_support_matrix", ROOT / "docs" / "gen_support_matrix.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    expected = module.render()
    actual = (ROOT / "docs" / "support-matrix.md").read_text(encoding="utf-8")
    assert actual == expected, "run: python docs/gen_support_matrix.py"


def test_docs_linked_from_readme() -> None:
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    for link in ("docs/support-matrix.md", "docs/power-state.md", "CHANGELOG.md"):
        assert "({})".format(link) in readme
