"""Layer rules: api -> services -> domain + db; domain depends on nothing; SQL only in app/db."""

import ast
import re
from pathlib import Path

import pytest

APP = Path(__file__).resolve().parent.parent / "app"

FORBIDDEN_IMPORTS = {
    "domain": ("app.db", "app.services", "app.api", "app.integrations", "fastapi", "sqlite3"),
    "db": ("app.services", "app.api", "fastapi"),
    "services": ("app.api", "fastapi"),
    "integrations": ("app.db", "app.services", "app.api", "fastapi"),
}
SQL = re.compile(r"\b(SELECT|INSERT INTO|UPDATE \w+ SET|DELETE FROM)\b")


def imports_of(path: Path) -> set[str]:
    names: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            names.add(node.module)
    return names


@pytest.mark.parametrize("layer", FORBIDDEN_IMPORTS)
def test_layer_does_not_import_upper_layers(layer):
    violations = [
        f"{path.relative_to(APP)} imports {name}"
        for path in (APP / layer).rglob("*.py")
        for name in imports_of(path)
        if name.startswith(FORBIDDEN_IMPORTS[layer])
    ]
    assert not violations


def test_sql_lives_only_in_db_layer():
    offenders = [
        str(path.relative_to(APP))
        for path in APP.rglob("*.py")
        if "db" not in path.relative_to(APP).parts and SQL.search(path.read_text(encoding="utf-8"))
    ]
    assert not offenders
