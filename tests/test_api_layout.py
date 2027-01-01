"""The API's layering (T12.3): routers do HTTP only, nothing in src/ imports Streamlit, fixed IDs.

The scans read the files' imports (as `tests/test_app_layout.py` does for app.py), so they hold
for a module the tests never import.
"""

import ast
import importlib
import pkgutil
import typing
from collections.abc import Mapping
from pathlib import Path

from fastapi.routing import APIRoute
from pydantic import BaseModel

from src import config
from src.api import routers, schemas
from src.api.app import create_app

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src"
ROUTERS = SRC / "api" / "routers"
# What a router never imports: the store, the agents, the tools and the retrieval; a service does.
ROUTER_FORBIDDEN = ("src.store", "src.agent", "src.tools", "src.rag")


def _imports(path: Path) -> set[str]:
    """Return every module a file imports, `from src import store` read as `src.store`."""
    found: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            found |= {alias.name for alias in node.names}
        elif isinstance(node, ast.ImportFrom) and node.module:
            found.add(node.module)
            found |= {f"{node.module}.{alias.name}" for alias in node.names}
    return found


def _within(name: str, packages: tuple[str, ...]) -> bool:
    """Return True if a module name is one of the packages or inside one."""
    return any(name == package or name.startswith(package + ".") for package in packages)


def test_nothing_in_src_imports_streamlit():
    """Every module under src/ imports no streamlit: the API and the scripts run without it."""
    found = {
        str(path.relative_to(ROOT)): sorted(
            name for name in _imports(path) if _within(name, ("streamlit",))
        )
        for path in SRC.rglob("*.py")
    }
    assert {path: names for path, names in found.items() if names} == {}


def test_no_router_imports_the_store_the_agents_the_tools_or_retrieval():
    """A router calls a service; the store, the agents, the tools and the RAG stay behind it."""
    routers_found = sorted(ROUTERS.glob("*.py"))
    assert [path.name for path in routers_found if path.name != "__init__.py"]
    found = {
        path.name: sorted(name for name in _imports(path) if _within(name, ROUTER_FORBIDDEN))
        for path in routers_found
    }
    assert {name: names for name, names in found.items() if names} == {}


def test_the_scan_sees_each_form_of_a_forbidden_import(tmp_path):
    """`import src.store`, `from src.store import x` and `from src import store` are all seen."""
    for line in ("import src.store.db", "from src.store import db", "from src import store"):
        module = tmp_path / "router.py"
        module.write_text(line + "\n", encoding="utf-8")
        assert any(_within(name, ROUTER_FORBIDDEN) for name in _imports(module)), line


def test_every_operation_has_a_fixed_unique_id_under_the_version_prefix():
    """Each route names its operation_id itself, once, and the app serves it under /api/v1."""
    from src.api import app as api_app

    # Read from the routers themselves: FastAPI names an operation that has none, so the document
    # alone cannot tell a fixed ID from a generated one.
    routes = [r for router in api_app.ROUTERS for r in router.routes if isinstance(r, APIRoute)]
    assert routes
    ids = [route.operation_id for route in routes]
    assert None not in ids and len(ids) == len(set(ids))
    document = create_app(docs=False).openapi()
    served = [op["operationId"] for item in document["paths"].values() for op in item.values()]
    assert sorted(served) == sorted(ids)
    assert all(path.startswith(config.API_PREFIX + "/") for path in document["paths"])


def test_every_router_module_is_served():
    """Each module in src/api/routers/ is in the app's ROUTERS (none forgotten)."""
    from src.api import app as api_app

    modules = [
        importlib.import_module(f"{routers.__name__}.{info.name}")
        for info in pkgutil.iter_modules(routers.__path__)
    ]
    assert sorted(id(module.router) for module in modules) == sorted(map(id, api_app.ROUTERS))


def _api_models() -> list[type[BaseModel]]:
    """Return every request and response model defined in src/api/schemas/."""
    models = []
    for info in pkgutil.iter_modules(schemas.__path__):
        module = importlib.import_module(f"{schemas.__name__}.{info.name}")
        models += [
            value
            for value in vars(module).values()
            if isinstance(value, type) and issubclass(value, BaseModel) and value is not BaseModel
        ]
    return models


def _has_free_keys(annotation: object) -> bool:
    """Return True if a type is, or holds, a dict or mapping whose keys the client chooses."""
    origin = typing.get_origin(annotation) or annotation
    if isinstance(origin, type) and issubclass(origin, (dict, Mapping)):
        return True
    return any(_has_free_keys(arg) for arg in typing.get_args(annotation))


def test_every_request_and_response_model_forbids_unknown_fields():
    """Every model in src/api/schemas/ refuses a field it does not have (extra='forbid')."""
    models = _api_models()
    assert models
    assert [m.__name__ for m in models if m.model_config.get("extra") != "forbid"] == []


def test_no_model_has_a_field_whose_keys_the_client_chooses():
    """No dict field: a 422 names a field by its place, and a free key is the client's text."""
    found = {
        f"{model.__name__}.{name}"
        for model in _api_models()
        for name, field in model.model_fields.items()
        if _has_free_keys(field.annotation)
    }
    assert found == set()
    assert _has_free_keys(dict[str, int]) and _has_free_keys(list[Mapping[str, int]] | None)
    assert not _has_free_keys(list[int] | None)
