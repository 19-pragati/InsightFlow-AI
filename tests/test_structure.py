"""Architecture rules from the approved technical design."""

import ast
import importlib
import pkgutil
import re
from pathlib import Path

import pytest

import insightflow

ROOT = Path(__file__).resolve().parents[1]
PURE_PACKAGES = ("insightflow/core", "insightflow/nlq", "insightflow/templates")
FORBIDDEN_IN_PURE = {"streamlit", "supabase"}


def all_modules():
    return [m.name for m in pkgutil.walk_packages(insightflow.__path__, "insightflow.")]


@pytest.mark.parametrize("module", all_modules())
def test_every_module_imports(module):
    importlib.import_module(module)


def imported_roots(path: Path) -> set[str]:
    roots = set()
    for node in ast.walk(ast.parse(path.read_text())):
        if isinstance(node, ast.Import):
            roots |= {a.name.split(".")[0] for a in node.names}
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            roots.add(node.module.split(".")[0])
    return roots


@pytest.mark.parametrize("path", [p for pkg in PURE_PACKAGES for p in (ROOT / pkg).glob("*.py")],
                         ids=lambda p: str(p.relative_to(ROOT)))
def test_engine_packages_do_not_import_streamlit_or_supabase(path):
    assert not imported_roots(path) & FORBIDDEN_IN_PURE


def test_config_and_models_are_streamlit_free():
    for name in ("config.py", "models.py"):
        assert "streamlit" not in imported_roots(ROOT / "insightflow" / name)


def test_navigation_points_at_existing_pages():
    referenced = re.findall(r'st\.Page\("([^"]+)"', (ROOT / "app.py").read_text())
    assert referenced, "no pages found in app.py"
    for page in referenced:
        assert (ROOT / page).is_file(), page
    on_disk = {f"pages/{p.name}" for p in (ROOT / "pages").glob("*.py")}
    assert on_disk == set(referenced)
