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
