"""Tests for the src/chat package: every old name kept, imports in any order, patches that land.

The two patch scans read the AST: they see a patch whose target is a name bound to the package
(`from src import chat`) or a "src.chat.<name>" string, and an import by name. They do not see
`setattr(src.chat, ...)` after a plain `import src.chat`, nor a caller that binds a patched name
at import time (`run = chat.run_turn`, a default argument); review checks those.
"""

import ast
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PACKAGE = ROOT / "src" / "chat"
# The public names of the chat module before T10.10 split it into a package (at 598ff0a), its
# logger left out (each module that logs has its own): the package must still give every one of
# them as chat.<name>, and no other.
OLD_NAMES = frozenset(
    """
    Step TurnKind Correction SourceCard SearchDetails TurnResult PromptMissingError ToolLoopError
    KnowledgeBaseSummary knowledge_base_summary prompt_version Prompt load_system_prompt
    answer_system_prompt search_queries find_chunks manifest_by_id escape_markdown format_authors
    markdown_url format_sources sources_block user_message build_messages strip_citations
    exchange_messages trim_history cited_labels PacedWriter remove_images source_cards
    stream_reply answer_with_tools fixed_text memory_text TurnDeps TurnCallbacks run_turn
    """.split()
)
# The modules of src/ that imported the chat module at their top before the split (T10.10's
# criterion 5); the scan below finds them and any added since.
TOP_IMPORTERS = frozenset(
    {
        "src.agent.graph",
        "src.agent.memory",
        "src.agent.review",
        "src.agent.search",
        "src.export_pdf",
        "src.weekly_review",
    }
)


def _modules() -> list[Path]:
    """Return the package's modules, its __init__ left out."""
    return sorted(path for path in PACKAGE.glob("*.py") if path.name != "__init__.py")


def _defined(path: Path) -> list[str]:
    """Return the public names a module defines at its top (functions, classes, assignments)."""
    names = []
    for node in ast.parse(path.read_text(encoding="utf-8")).body:
        if isinstance(node, ast.FunctionDef | ast.ClassDef):
            names.append(node.name)
        elif isinstance(node, ast.Assign):
            names.extend(t.id for t in node.targets if isinstance(t, ast.Name))
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            names.append(node.target.id)
    return [name for name in names if not name.startswith("_") and name != "logger"]


def _run(code: str, *args: str) -> subprocess.Popen[str]:
    """Start a fresh interpreter at the repository root on code; this one's patches stay here."""
    return subprocess.Popen(
        [sys.executable, "-c", code, *args],
        cwd=ROOT,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )


def test_the_package_defines_the_old_module_s_names_each_once():
    """The modules define exactly the old public names, none of them in two modules."""
    defined = [name for path in _modules() for name in _defined(path)]
    assert len(defined) == len(set(defined)), sorted({n for n in defined if defined.count(n) > 1})
    assert set(defined) == OLD_NAMES


def test_every_old_name_is_read_through_the_package_from_its_own_module():
    """chat.<name> is the object its module defines, and the package exports exactly those."""
    # In a fresh interpreter: this one's conftest has patched run_turn on the package.
    check = (
        "import importlib, json, sys\n"
        "from src import chat\n"
        "assert sorted(chat.__all__) == sorted(set(chat.__all__)), chat.__all__\n"
        "for module_name, names in json.loads(sys.argv[1]).items():\n"
        "    module = importlib.import_module('src.chat.' + module_name)\n"
        "    wrong = [n for n in names if getattr(chat, n) is not getattr(module, n)]\n"
        "    assert not wrong, wrong\n"
        "print(json.dumps(sorted(chat.__all__)))\n"
    )
    defined = {path.stem: _defined(path) for path in _modules()}
    process = _run(check, json.dumps(defined))
    out, err = process.communicate(timeout=120)
    assert process.returncode == 0, err
    assert set(json.loads(out)) == OLD_NAMES


def test_the_init_only_gathers_the_modules():
    """The package's __init__ defines nothing but __all__ and imports every module, no more."""
    init = PACKAGE / "__init__.py"
    tree = ast.parse(init.read_text(encoding="utf-8"))
    assert _defined(init) == []
    assigned = [t.id for n in tree.body if isinstance(n, ast.Assign) for t in n.targets]
    assert assigned == ["__all__"]
    assert not [n for n in tree.body if isinstance(n, ast.FunctionDef | ast.ClassDef)]
    imported = {node.module for node in tree.body if isinstance(node, ast.ImportFrom)}
    assert imported == {f"src.chat.{path.stem}" for path in _modules()}


def _imports_chat_at_top(tree: ast.Module) -> bool:
    """Return True when a module imports src.chat (or a module of it) among its top statements."""
    for node in tree.body:
        if isinstance(node, ast.ImportFrom) and node.module is not None:
            if node.module == "src" and any(alias.name == "chat" for alias in node.names):
                return True
            if node.module == "src.chat" or node.module.startswith("src.chat."):
                return True
        if isinstance(node, ast.Import) and any(
            alias.name == "src.chat" or alias.name.startswith("src.chat.") for alias in node.names
        ):
            return True
    return False


def _top_importers() -> set[str]:
    """Return the modules of src/, outside src/chat/, that import src.chat at their top."""
    found = set()
    for path in sorted((ROOT / "src").rglob("*.py")):
        if PACKAGE in path.parents:
            continue
        if _imports_chat_at_top(ast.parse(path.read_text(encoding="utf-8"))):
            parts = path.relative_to(ROOT).with_suffix("").parts
            found.add(".".join(parts[:-1] if parts[-1] == "__init__" else parts))
    return found


def test_the_package_imports_whichever_module_comes_first():
    """src.chat and every module of src/ that imports it at its top import first, each alone."""
    importers = _top_importers()
    assert TOP_IMPORTERS <= importers
    first = sorted({"src.chat", *importers})
    # One fresh interpreter per module, run side by side: each imports that module first.
    processes = {
        name: _run("import importlib, sys; importlib.import_module(sys.argv[1])", name)
        for name in first
    }
    failed = {}
    try:
        for name, process in processes.items():
            _, err = process.communicate(timeout=180)
            if process.returncode != 0:
                failed[name] = err.strip().splitlines()[-1:]
    finally:
        # A timeout raises above; the interpreters still running are stopped, none left behind.
        for process in processes.values():
            if process.poll() is None:
                process.kill()
    assert failed == {}


def _read_by_bare_name() -> set[str]:
    """Return every name a module of src/chat/ reads by bare name: own, a sibling's, imported."""
    names = set()
    for path in _modules():
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load):
                names.add(node.id)
    return names


def _chat_aliases(tree: ast.Module) -> set[str]:
    """Return the names a test file binds to the src.chat package."""
    aliases = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module == "src":
            aliases |= {alias.asname or alias.name for alias in node.names if alias.name == "chat"}
        if isinstance(node, ast.Import):
            aliases |= {alias.asname for alias in node.names if alias.name == "src.chat"} - {None}
    return aliases


def _patched_on_the_package(node: ast.AST, aliases: set[str]) -> str | None:
    """Return the name a setattr or patch call sets on the package itself, else None."""
    if not (isinstance(node, ast.Call) and node.args):
        return None
    func = node.func
    called = getattr(func, "attr", None) or getattr(func, "id", None)
    if called not in {"setattr", "object", "patch"}:
        return None
    first = node.args[0]
    if isinstance(first, ast.Name) and first.id in aliases and len(node.args) > 1:
        second = node.args[1]
        if isinstance(second, ast.Constant) and isinstance(second.value, str):
            return second.value
    if isinstance(first, ast.Constant) and isinstance(first.value, str):
        prefix, _, name = first.value.rpartition(".")
        if prefix == "src.chat":
            return name
    return None


def _package_patches() -> dict[str, list[str]]:
    """Return each name a test patches on the package, with the places it does."""
    found: dict[str, list[str]] = {}
    for path in sorted((ROOT / "tests").glob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        aliases = _chat_aliases(tree)
        for node in ast.walk(tree):
            name = _patched_on_the_package(node, aliases)
            if name is not None:
                found.setdefault(name, []).append(f"{path.name}:{node.lineno}")
    return found


def test_no_test_patches_on_the_package_a_name_the_package_reads_by_bare_name():
    """A patch of such a name would miss its reader inside the package, so it must target it."""
    read = _read_by_bare_name()
    # The names the tests patched on the module before the split, read inside the package now.
    assert {"embed_queries", "load_manifest", "_NUTRITION_ONLY"} <= read
    patches = _package_patches()
    assert {name: places for name, places in patches.items() if name in read} == {}


def test_callers_read_the_names_tests_patch_on_the_package_through_it():
    """No caller imports by name what a test patches on the package, so it reads chat.<name>."""
    patched = set(_package_patches())
    assert {"run_turn", "manifest_by_id", "load_system_prompt"} <= patched
    callers = [
        path
        for folder in ("src", "views", "scripts")
        for path in sorted((ROOT / folder).rglob("*.py"))
        if PACKAGE not in path.parents
    ] + [ROOT / "app.py"]
    found = [
        f"{path.relative_to(ROOT).as_posix()}:{node.lineno}"
        for path in callers
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
        if isinstance(node, ast.ImportFrom)
        and node.module is not None
        and (node.module == "src.chat" or node.module.startswith("src.chat."))
        and any(alias.name in patched for alias in node.names)
    ]
    assert found == []
