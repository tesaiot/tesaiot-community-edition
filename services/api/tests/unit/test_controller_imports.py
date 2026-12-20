"""A name imported inside a route body fails only when the route is called."""
import ast
from pathlib import Path

API = Path(__file__).resolve().parents[2] / "api"


def _defined(path):
    names = set()
    for node in ast.walk(ast.parse(path.read_text())):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names.add(node.name)
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            names.update(a.asname or a.name.split(".")[0] for a in node.names)
        elif isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
            names.add(node.id)
    return names


def test_public_key_routes_import_functions_that_exist():
    routes = {"register_device_public_key", "get_device_public_key"}
    missing = []
    for node in ast.walk(ast.parse((API / "controllers" / "devices.py").read_text())):
        if not isinstance(node, ast.FunctionDef) or node.name not in routes:
            continue
        for imp in ast.walk(node):
            if isinstance(imp, ast.ImportFrom) and imp.level == 2 and imp.module.startswith("services."):
                target = API / (imp.module.replace(".", "/") + ".py")
                missing += [f"{node.name}: {imp.module}.{a.name}"
                            for a in imp.names if a.name not in _defined(target)]
    assert missing == []


def _missing_imports():
    """Every ``from .module import name`` of the application factory and the
    controllers whose module is a file of the package and does not define it."""
    missing = []
    for source in [API / "__init__.py", *sorted((API / "controllers").rglob("*.py"))]:
        package = source.parent
        for node in ast.walk(ast.parse(source.read_text(encoding="utf-8"))):
            if not (isinstance(node, ast.ImportFrom) and node.level and node.module):
                continue
            base = package
            for _ in range(node.level - 1):
                base = base.parent
            target = base.joinpath(*node.module.split("."))
            module = target.with_suffix(".py")
            if not module.is_file():
                continue
            missing += [f"{source.relative_to(API)}:{node.lineno} {node.module}.{a.name}"
                        for a in node.names if a.name != "*" and a.name not in _defined(module)]
    return missing


def test_every_route_imports_only_names_that_exist():
    assert _missing_imports() == []
