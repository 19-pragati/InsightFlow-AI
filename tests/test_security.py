"""Guards against unsafe code paths, leaked credentials and committed private data."""

import ast
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SOURCE_FILES = [ROOT / "app.py", *ROOT.glob("pages/*.py"), *ROOT.glob("insightflow/**/*.py")]
BANNED_CALLS = {"eval", "exec", "compile", "__import__"}
BANNED_ATTRIBUTE_CALLS = {"query", "eval"}  # DataFrame.query / pd.eval / df.eval
BANNED_MODULES = {"pickle", "marshal", "shelve"}


@pytest.mark.parametrize("path", SOURCE_FILES, ids=lambda p: str(p.relative_to(ROOT)))
def test_no_dynamic_code_execution(path):
    tree = ast.parse(path.read_text())
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            func = node.func
            if isinstance(func, ast.Name):
                assert func.id not in BANNED_CALLS, f"{path}:{node.lineno} calls {func.id}()"
            if isinstance(func, ast.Attribute):
                assert func.attr not in BANNED_ATTRIBUTE_CALLS, f"{path}:{node.lineno} calls .{func.attr}()"
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            names = [a.name for a in node.names] if isinstance(node, ast.Import) else [node.module or ""]
            assert not {n.split(".")[0] for n in names} & BANNED_MODULES, f"{path}:{node.lineno}"


SECRET_PATTERNS = [
    re.compile(r"eyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}"),  # JWT keys
    re.compile(r"sb_(secret|publishable)_[A-Za-z0-9_-]{16,}"),                    # new-style keys
    re.compile(r"postgres(ql)?://[^\s:@]+:[^\s@]+@"),                             # DB URLs with passwords
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
]


def repo_files():
    skip = {".git", ".venv", "venv", "__pycache__", ".pytest_cache"}
    for path in ROOT.rglob("*"):
        if path.is_file() and not skip & set(path.relative_to(ROOT).parts) and path.suffix != ".pyc":
            yield path


def test_no_credentials_in_repository():
    offenders = []
    for path in repo_files():
        try:
            text = path.read_text(errors="ignore")
        except OSError:
            continue
        if any(p.search(text) for p in SECRET_PATTERNS):
            offenders.append(str(path.relative_to(ROOT)))
    assert not offenders, f"possible credentials in: {offenders}"


@pytest.mark.skipif(shutil.which("git") is None or not (ROOT / ".git").exists(), reason="needs a git checkout")
@pytest.mark.parametrize(
    "path, ignored",
    [
        (".streamlit/secrets.toml", True),
        ("nested/secrets.toml", True),
        (".env", True),
        (".env.local", True),
        ("data/customers.csv", True),
        ("data/private/payroll.xlsx", True),
        ("uploads/file.csv", True),
        (".streamlit/secrets.toml.example", False),
        (".streamlit/config.toml", False),
        ("data/samples/retail_orders.csv", False),
        ("data/samples/README.md", False),
    ],
)
def test_gitignore_blocks_secrets_and_private_data(path, ignored):
    result = subprocess.run(["git", "check-ignore", "-q", "--no-index", path], cwd=ROOT)
    assert (result.returncode == 0) is ignored, path


def test_secrets_example_has_only_placeholders():
    text = (ROOT / ".streamlit/secrets.toml.example").read_text()
    assert "YOUR-PROJECT-REF" in text and "YOUR-PUBLISHABLE-KEY" in text
    assert "service_role" not in text.replace("service-role", "")
