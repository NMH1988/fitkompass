"""The JavaScript packages' licences, read offline from the installed `node_modules` (T12.2).

`.claude/rules/copyright.md` rule 9 asks for every dependency's licence to be checked before it is
added; this is the JavaScript side of `tests/test_dependency_licences.py` (T1.11), for the web app
of Epic 12 (`docs/TARGET_ARCHITECTURE.md` section 3.2). It reads the workspace's own
`package.json` files (the repository root, `apps/*` and `packages/*`) and follows their
dependencies through the installed packages the way Node finds them (each ancestor's
`node_modules`, which also covers pnpm's `.pnpm` layout, where a package's dependencies sit beside
it), keyed by each package's real folder, so two versions of a name are both checked.

Two bars, as the owner chose on 2026-12-14 (T12.2):

- **Runtime** (what the browser receives; `dependencies` stand in for the shipped bundle, as
  the bundler takes whatever is imported, so T12.5 forbids importing a dev tool from app code
  and builds the third-party licence file from the bundle itself): the workspace's
  `dependencies` and `optionalDependencies` and everything they pull in, peers included when
  installed (not the ones a package marks optional), are held to the same `ALLOWED` list as
  the Python packages (`tests/licence_rules.py`): MPL-2.0 is allowed, LGPL and GPL are not
  (T1.11).
- **Dev** (build and test tools: `devDependencies` and what only they pull in, never shipped):
  fail only on a copyleft, proprietary, missing or unrecognised licence. "Recognised" means
  `ALLOWED` or the few other permissive licences in `DEV_EXTRA`; anything else needs a hand check.
  A package reached from both is held to the runtime bar.

A licence is read from `license` (an SPDX expression, or `{"type": ...}`), else from the old
`licenses` array (every entry must pass). npm's `UNLICENSED` and `SEE LICENSE IN <file>` fail, as
does a missing field. A package the owner checked by hand goes into `JS_LICENCE_EXCEPTIONS` with the
exact text, the reason and the date; the entry stops applying when that text changes or the
package leaves both sets. The workspace folders the check is given (`workspace_projects()`) are
ours: not checked, but their dependencies are followed. A dependency that is not installed, or
whose real folder lies outside the repository (a `link:` to another folder), is a problem.

Until the web app exists (T12.5) there is no `pnpm-lock.yaml`, and the walk of the real tree is
skipped with that reason; once the lockfile exists, a missing `node_modules` fails, so CI must
install the packages (frozen) before pytest (T12.5). What it does not check: whether a package's
`license` field is right or it bundles code under another licence (the third-party licence file
the build writes, T12.5, carries the notices), fonts and images (`docs/SOURCES.md`), and packages
installed only on another platform (optional native builds; CI runs on Linux), or an optional
peer a runtime package imports when present but the app installs only as a dev tool (held to
the dev bar; optional peers are mostly type-only, such as `typescript`). pnpm's
`enableGlobalVirtualStore`, a `virtualStoreDir` outside the repository and
`dependenciesMeta.injected` make the check fail (packages outside the repository, a workspace
package with no licence), so the web app does not use them (T12.5). No network.
"""

import json
import os
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path

import pytest

from tests.licence_rules import ALIASES, ALLOWED, HandChecked, spdx_allowed

ROOT = Path(__file__).resolve().parents[1]
LOCKFILE = ROOT / "pnpm-lock.yaml"
# Where the workspace's own package.json files live (T12.5's monorepo, TARGET_ARCHITECTURE 3.2).
WORKSPACE_GLOBS = ("package.json", "apps/*/package.json", "packages/*/package.json")

# Permissive licences seen in JavaScript build and test tool trees that are not in `ALLOWED`. A
# dev tool under one of these passes; a runtime package does not. None is copyleft or restricts
# use: the Unlicense and WTFPL put the work in or near the public domain, CC-BY-3.0 needs credit
# only, Python-2.0 is Python's own permissive licence, and the two Unicode licences cover Unicode's
# data files.
DEV_EXTRA = frozenset(
    name.lower()
    for name in (
        "Unlicense",
        "WTFPL",
        "CC-BY-3.0",
        "Python-2.0",
        "Unicode-3.0",
        "Unicode-DFS-2016",
    )
)
DEV_ALLOWED = ALLOWED | DEV_EXTRA

# JavaScript packages whose metadata the check cannot accept but whose licence the owner checked
# by hand, by package name. None yet; an entry has the shape of the Python check's.
JS_LICENCE_EXCEPTIONS: dict[str, HandChecked] = {}


@dataclass(frozen=True)
class Package:
    """An installed package: its name, version, the licence text it reads and its real folder."""

    name: str
    version: str
    licence: str
    folder: Path

    @property
    def key(self) -> str:
        """Return `name@version`, as a report names it."""
        return f"{self.name}@{self.version}"


@dataclass
class Report:
    """What a walk found: the packages checked on each bar (key to licence) and every problem."""

    runtime: dict[str, str] = field(default_factory=dict)
    dev: dict[str, str] = field(default_factory=dict)
    problems: list[str] = field(default_factory=list)


def read_manifest(folder: Path) -> dict:
    """Return a folder's `package.json` as a dict."""
    return json.loads((folder / "package.json").read_text(encoding="utf-8"))


def read_package_licence(manifest: dict) -> str:
    """Return the licence a manifest declares, as an expression, or "" when it declares none."""
    licence = manifest.get("license")
    if isinstance(licence, dict):
        licence = licence.get("type")
    if isinstance(licence, str) and licence.strip():
        return licence.strip()
    legacy = manifest.get("licenses")
    if isinstance(legacy, list) and legacy:
        names = [entry.get("type") if isinstance(entry, dict) else entry for entry in legacy]
        if all(isinstance(name, str) and name.strip() for name in names):
            # The old array gives no operator, so every entry must pass.
            return " AND ".join(f"({name.strip()})" for name in names)
    return ""


def js_licence_allowed(text: str, allowed: frozenset[str] = ALLOWED) -> bool:
    """Whether a package's licence text is satisfied by `allowed`; unrecognised text is not."""
    if not text or text.upper() == "UNLICENSED" or text.upper().startswith("SEE LICENSE IN"):
        return False
    text = ALIASES.get(" ".join(text.lower().split()), text)
    try:
        return spdx_allowed(text, allowed)
    except ValueError:
        return False


def resolve(name: str, start: Path, top: Path) -> Path | None:
    """Find a dependency as Node does, from `start` up to `top`, and return its real folder."""
    for folder in (start, *start.parents):
        if folder.name != "node_modules":
            candidate = folder / "node_modules" / name
            if (candidate / "package.json").is_file():
                return candidate.resolve()
        if folder == top:
            break
    return None


def _edges(manifest: dict, with_dev: bool) -> Iterable[tuple[str, bool]]:
    """Yield the dependencies a manifest names, each with whether it may be missing."""
    optional = manifest.get("optionalDependencies") or {}
    peers_meta = manifest.get("peerDependenciesMeta") or {}
    for name in manifest.get("dependencies") or {}:
        # npm lets an `optionalDependencies` entry override the same name in `dependencies`.
        if name not in optional:
            yield name, False
    for name in optional:
        yield name, True
    # A peer is provided by whoever installs the package; it is followed when it is installed,
    # unless the package marks it optional (often a type-only peer such as `typescript`), as a
    # package that really uses it at run time lists it as its own dependency.
    for name in manifest.get("peerDependencies") or {}:
        meta = peers_meta.get(name)
        if not (isinstance(meta, dict) and meta.get("optional") is True):
            yield name, True
    if with_dev:
        for name in manifest.get("devDependencies") or {}:
            yield name, False


def walk(
    starts: list[tuple[Path, bool]], top: Path, problems: list[str]
) -> dict[Path, tuple[Package, dict]]:
    """Follow dependencies from the workspace folders and return every third-party package found."""
    # Each start is a workspace folder and whether to follow its `devDependencies` (the dev walk
    # does, the runtime walk does not). The starts are the workspace's own code, whatever their
    # manifest says; every other folder is a third-party package.
    top = top.resolve()
    own_folders = {folder.resolve() for folder, _ in starts}
    found: dict[Path, tuple[Package, dict]] = {}
    seen: set[Path] = set()
    # Breadth first, with every start queued before any child: a workspace package that another
    # one depends on is reached first as a start, so its `devDependencies` are still followed.
    todo: list[tuple[Path, bool]] = [(folder.resolve(), with_dev) for folder, with_dev in starts]
    while todo:
        folder, with_dev = todo.pop(0)
        if folder in seen:
            continue
        seen.add(folder)
        manifest = read_manifest(folder)
        own = folder in own_folders
        parent = manifest.get("name") or folder.name
        for name, may_miss in _edges(manifest, with_dev and own):
            child = resolve(name, folder, top)
            if child is None:
                if not may_miss:
                    problems.append(
                        f"{name} (required by {parent}) is not installed: run "
                        "pnpm install --frozen-lockfile"
                    )
                continue
            if not child.is_relative_to(top):
                problems.append(
                    f"{name} (required by {parent}) is installed outside the repository; "
                    "check it by hand"
                )
                continue
            todo.append((child, False))
        if not own:
            package = Package(
                str(manifest.get("name") or folder.name),
                str(manifest.get("version") or "?"),
                read_package_licence(manifest),
                folder,
            )
            found[folder] = (package, manifest)
    return found


def check(
    projects: list[Path], top: Path, exceptions: dict[str, HandChecked] | None = None
) -> Report:
    """Check the licences of all the workspace folders pull in, on the runtime and dev bars."""
    exceptions = JS_LICENCE_EXCEPTIONS if exceptions is None else exceptions
    report = Report()
    runtime = walk([(folder, False) for folder in projects], top, report.problems)
    dev_problems: list[str] = []
    everything = walk([(folder, True) for folder in projects], top, dev_problems)
    # The dev walk passes the runtime packages again, so it repeats their missing dependencies.
    report.problems += [problem for problem in dev_problems if problem not in report.problems]
    dev = {folder: entry for folder, entry in everything.items() if folder not in runtime}
    names: set[str] = set()
    for bar, packages, allowed in (
        ("runtime", runtime, ALLOWED),
        ("dev", dev, DEV_ALLOWED),
    ):
        checked = report.runtime if bar == "runtime" else report.dev
        for package, _ in sorted(packages.values(), key=lambda entry: entry[0].key):
            checked[package.key] = package.licence
            names.add(package.name)
            exception = exceptions.get(package.name)
            if exception is not None:
                if package.licence != exception.licence:
                    report.problems.append(
                        f"{package.key}: its exception is for {exception.licence!r}, but it now "
                        f"reads {package.licence!r}; check it again"
                    )
            elif not js_licence_allowed(package.licence, allowed):
                kind = (
                    "is not allowed in the shipped bundle"
                    if bar == "runtime"
                    else "is copyleft, proprietary or not recognised for a dev tool"
                )
                report.problems.append(
                    f"{bar} package {package.key}: licence {package.licence or '(none)'!r} {kind}; "
                    "check it by hand (copyright rule 9)"
                )
    for name in sorted(set(exceptions) - names):
        report.problems.append(f"{name} has a licence exception but is not installed")
    return report


def workspace_projects(root: Path = ROOT) -> list[Path]:
    """Return the folders of the workspace's own package.json files."""
    return sorted({path.parent for pattern in WORKSPACE_GLOBS for path in root.glob(pattern)})


# The real tree.


def test_javascript_packages_have_allowed_licences():
    """Every installed JavaScript package meets its bar, once the web app has a lockfile (T12.2)."""
    if not LOCKFILE.exists():
        pytest.skip("no pnpm-lock.yaml yet: the web app and its packages come with T12.5")
    projects = workspace_projects()
    assert projects, "pnpm-lock.yaml exists but no workspace package.json was found"
    if not (ROOT / "node_modules").is_dir():
        pytest.fail(
            "pnpm-lock.yaml exists but node_modules does not: run pnpm install --frozen-lockfile"
        )
    report = check(projects, ROOT)
    assert not report.problems, "\n".join(report.problems)
    assert report.runtime, "the walk found no runtime package"


def test_the_exceptions_are_the_ones_checked_by_hand():
    """No JavaScript package needs a hand check yet; every future entry has a reason and a date."""
    assert JS_LICENCE_EXCEPTIONS == {}
    assert all(entry.reason and entry.checked for entry in JS_LICENCE_EXCEPTIONS.values())


def test_the_dev_extra_is_permissive_and_apart_from_the_runtime_list():
    """`DEV_EXTRA` adds only permissive licences, none already in `ALLOWED`, none copyleft."""
    assert not DEV_EXTRA & ALLOWED
    copyleft = ("gpl", "lgpl", "agpl", "sspl", "eupl", "busl", "polyform", "-nc", "-nd", "-sa")
    assert not [name for name in DEV_EXTRA if any(word in name for word in copyleft)]


# Synthetic trees.


def write_manifest(folder: Path, **fields) -> Path:
    """Write a package.json with these fields into a folder and return the folder."""
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "package.json").write_text(json.dumps(fields), encoding="utf-8")
    return folder


def install(
    base: Path, name: str, licence: object = "MIT", version: str = "1.0.0", **fields
) -> Path:
    """Install a fake package under `base/node_modules/<name>` and return its folder."""
    if licence is not None:
        fields["license"] = licence
    return write_manifest(base / "node_modules" / name, name=name, version=version, **fields)


def app(root: Path, **fields) -> Path:
    """Write the workspace's own private package.json at `root` and return `root`."""
    return write_manifest(root, name="web", version="0.0.0", private=True, **fields)


def problems_for(root: Path, exceptions: dict[str, HandChecked] | None = None) -> list[str]:
    """Check the tree at `root` as one workspace package and return the problems."""
    return check([root], root, exceptions or {}).problems


def test_an_mit_tree_passes_and_the_walk_follows_node_lookup(tmp_path):
    """A clean tree passes; a dependency is found nested in its parent or hoisted above it."""
    app(tmp_path, dependencies={"a": "1"})
    a = install(tmp_path, "a", dependencies={"b": "1", "c": "1"})
    install(a, "b", licence="ISC")
    install(tmp_path, "c", licence="Apache-2.0")
    report = check([tmp_path], tmp_path, {})
    assert report.problems == []
    assert report.runtime == {"a@1.0.0": "MIT", "b@1.0.0": "ISC", "c@1.0.0": "Apache-2.0"}
    assert report.dev == {}


@pytest.mark.parametrize("licence", ["GPL-3.0-only", "GPL-2.0-or-later", "AGPL-3.0-only"])
def test_a_gpl_runtime_package_fails(tmp_path, licence):
    """A GPL licence deep in the runtime tree fails, naming the package (T12.2's criterion)."""
    app(tmp_path, dependencies={"ui": "1"})
    install(tmp_path, "ui", dependencies={"deep": "1"})
    install(tmp_path, "deep", licence=licence, version="3.1.0")
    [problem] = problems_for(tmp_path)
    assert problem.startswith(f"runtime package deep@3.1.0: licence {licence!r} is not allowed")


@pytest.mark.parametrize("licence", ["LGPL-3.0-only", "LGPL-2.1-or-later", "LGPL-3.0"])
def test_an_lgpl_runtime_package_fails(tmp_path, licence):
    """LGPL in the shipped bundle fails, as the owner decided for Python in T1.11 (T12.2)."""
    app(tmp_path, dependencies={"date-lib": "1"})
    install(tmp_path, "date-lib", licence=licence)
    [problem] = problems_for(tmp_path)
    assert problem.startswith(f"runtime package date-lib@1.0.0: licence {licence!r}")


@pytest.mark.parametrize(
    "licence",
    [
        "MIT",
        "(MIT OR GPL-3.0-only)",
        "Apache-2.0 WITH LLVM-exception",
        "MPL-2.0",
        "CC-BY-4.0",
        "BlueOak-1.0.0",
        "(MIT AND Zlib)",
        "Apache 2.0",
        {"type": "MIT"},
    ],
)
def test_allowed_runtime_licences_pass(tmp_path, licence):
    """Allowed identifiers, a choice that includes one, an exception, aliases and objects pass."""
    app(tmp_path, dependencies={"lib": "1"})
    install(tmp_path, "lib", licence=licence)
    assert problems_for(tmp_path) == []


@pytest.mark.parametrize(
    "licence",
    [
        None,
        "",
        "UNLICENSED",
        "SEE LICENSE IN LICENSE.md",
        "MIT AND GPL-3.0-only",
        "Unlicense",
        "CC-BY-NC-4.0",
        "(MIT",
        {"url": "https://example.test/licence"},
    ],
)
def test_other_runtime_licences_fail(tmp_path, licence):
    """Missing, proprietary, copyleft, dev-only, non-commercial and broken licences fail."""
    app(tmp_path, dependencies={"lib": "1"})
    install(tmp_path, "lib", licence=licence)
    assert len(problems_for(tmp_path)) == 1


@pytest.mark.parametrize(
    ("legacy", "passes"),
    [
        ([{"type": "MIT"}, {"type": "Apache-2.0"}], True),
        (["MIT"], True),
        ([{"type": "MIT"}, {"type": "GPL-2.0-only"}], False),
        ([{"url": "https://example.test"}], False),
        ([], False),
    ],
)
def test_the_old_licenses_array_needs_every_entry_to_pass(tmp_path, legacy, passes):
    """With no `license` field, every entry of the old `licenses` array must be allowed."""
    app(tmp_path, dependencies={"old": "1"})
    install(tmp_path, "old", licence=None, licenses=legacy)
    assert (problems_for(tmp_path) == []) is passes


@pytest.mark.parametrize(
    ("licence", "passes"),
    [
        ("MIT", True),
        ("Unlicense", True),
        ("CC-BY-3.0", True),
        ("Python-2.0", True),
        ("GPL-3.0-only", False),
        ("LGPL-3.0-or-later", False),
        ("SSPL-1.0", False),
        ("BUSL-1.1", False),
        ("UNLICENSED", False),
        (None, False),
        ("Some Custom Licence", False),
    ],
)
def test_dev_tools_fail_only_on_copyleft_or_unknown(tmp_path, licence, passes):
    """A dev tool passes on a permissive licence and fails on copyleft, proprietary or unknown."""
    app(tmp_path, devDependencies={"bundler": "1"})
    install(tmp_path, "bundler", licence=licence)
    report = check([tmp_path], tmp_path, {})
    assert "bundler@1.0.0" in report.dev
    assert report.runtime == {}
    assert (report.problems == []) is passes
    if not passes:
        assert report.problems[0].startswith("dev package bundler@1.0.0: ")


def test_a_package_used_by_both_is_held_to_the_runtime_bar(tmp_path):
    """A package the bundle and a dev tool both pull in counts as runtime, not dev."""
    app(tmp_path, dependencies={"shared": "1"}, devDependencies={"tool": "1"})
    install(tmp_path, "tool", dependencies={"shared": "1"})
    install(tmp_path, "shared", licence="Unlicense")
    report = check([tmp_path], tmp_path, {})
    assert "shared@1.0.0" in report.runtime and "shared@1.0.0" not in report.dev
    [problem] = report.problems
    assert problem.startswith("runtime package shared@1.0.0")


def test_a_dev_tools_dependencies_are_dev_too(tmp_path):
    """What only a dev tool pulls in is checked on the dev bar."""
    app(tmp_path, devDependencies={"test-runner": "1"})
    install(tmp_path, "test-runner", dependencies={"glob": "1"})
    install(tmp_path, "glob", licence="BlueOak-1.0.0")
    report = check([tmp_path], tmp_path, {})
    assert set(report.dev) == {"test-runner@1.0.0", "glob@1.0.0"}
    assert report.problems == []


def test_a_missing_dependency_fails_but_a_missing_optional_or_peer_does_not(tmp_path):
    """A required dependency that is not installed fails; optional ones and peers may be missing."""
    app(tmp_path, dependencies={"lib": "1"})
    install(
        tmp_path,
        "lib",
        dependencies={"needed": "1"},
        optionalDependencies={"native-build": "1"},
        peerDependencies={"react": "19"},
    )
    assert problems_for(tmp_path) == [
        "needed (required by lib) is not installed: run pnpm install --frozen-lockfile"
    ]


def test_an_installed_peer_is_checked(tmp_path):
    """A peer that is installed is part of the runtime set and must pass."""
    app(tmp_path, dependencies={"widget": "1"})
    install(tmp_path, "widget", peerDependencies={"engine": "1"})
    install(tmp_path, "engine", licence="GPL-3.0-only")
    [problem] = problems_for(tmp_path)
    assert problem.startswith("runtime package engine@1.0.0")


def test_scoped_packages_and_two_versions_of_a_name_are_checked(tmp_path):
    """A scoped name resolves, and two versions of one name are reported apart."""
    app(tmp_path, dependencies={"@scope/ui": "1", "util": "2"})
    ui = install(tmp_path, "@scope/ui", dependencies={"util": "1"})
    install(ui, "util", version="1.0.0")
    install(tmp_path, "util", version="2.0.0", licence="GPL-3.0-only")
    report = check([tmp_path], tmp_path, {})
    assert {"@scope/ui@1.0.0", "util@1.0.0", "util@2.0.0"} <= set(report.runtime)
    [problem] = report.problems
    assert problem.startswith("runtime package util@2.0.0")


def test_a_dependency_cycle_ends(tmp_path):
    """Packages that depend on each other are each checked once."""
    app(tmp_path, dependencies={"a": "1"})
    install(tmp_path, "a", dependencies={"b": "1"})
    install(tmp_path, "b", dependencies={"a": "1"})
    report = check([tmp_path], tmp_path, {})
    assert set(report.runtime) == {"a@1.0.0", "b@1.0.0"}


def link(target: Path, at: Path) -> None:
    """Link a folder to `target` as pnpm does, with a junction where Windows refuses a symlink."""
    at.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.symlink(target, at, target_is_directory=True)
    except OSError:
        if os.name != "nt":
            pytest.skip("this system cannot make symbolic links")
        import _winapi  # Windows only: a junction needs no special privilege.

        _winapi.CreateJunction(str(target), str(at))


def test_the_workspaces_own_packages_are_followed_not_checked(tmp_path):
    """The workspace folders given are ours: not checked, but their dependencies are."""
    web = app(tmp_path / "apps" / "web", dependencies={"@app/i18n": "workspace:*"})
    i18n = write_manifest(
        tmp_path / "packages" / "i18n",
        name="@app/i18n",
        private=True,
        dependencies={"i18next": "27"},
        devDependencies={"linter": "1"},
    )
    link(i18n, web / "node_modules" / "@app" / "i18n")
    install(i18n, "i18next", licence="GPL-3.0-only")
    install(i18n, "linter")
    report = check([web, i18n], tmp_path, {})
    assert "@app/i18n@?" not in report.runtime
    assert set(report.runtime) == {"i18next@1.0.0"}
    # The workspace package is a start too, so its own dev tools are walked on the dev bar.
    assert set(report.dev) == {"linter@1.0.0"}
    [problem] = report.problems
    assert problem.startswith("runtime package i18next@1.0.0")


def test_a_private_folder_outside_the_repository_is_a_problem(tmp_path):
    """A `link:` to a folder outside the repository is reported, not taken as our own code."""
    repo = tmp_path / "repo"
    app(repo, dependencies={"outside": "link:../elsewhere"})
    elsewhere = write_manifest(
        tmp_path / "elsewhere", name="outside", private=True, license="GPL-3.0-only"
    )
    link(elsewhere, repo / "node_modules" / "outside")
    report = check([repo], repo, {})
    assert report.runtime == {}
    assert report.problems == [
        "outside (required by web) is installed outside the repository; check it by hand"
    ]


def test_an_optional_entry_overrides_the_same_dependency(tmp_path):
    """A name in both `dependencies` and `optionalDependencies` may be missing, as npm reads it."""
    app(tmp_path, dependencies={"watcher": "1"})
    install(
        tmp_path,
        "watcher",
        dependencies={"native-build": "2"},
        optionalDependencies={"native-build": "2"},
    )
    assert problems_for(tmp_path) == []


def test_an_optional_peer_is_not_followed(tmp_path):
    """A peer the package marks optional (a type-only peer) is not part of the runtime set."""
    app(tmp_path, dependencies={"i18n-lib": "1"}, devDependencies={"compiler": "7"})
    install(
        tmp_path,
        "i18n-lib",
        peerDependencies={"compiler": "*"},
        peerDependenciesMeta={"compiler": {"optional": True}},
    )
    install(tmp_path, "compiler", licence="Unlicense")
    report = check([tmp_path], tmp_path, {})
    assert set(report.runtime) == {"i18n-lib@1.0.0"}
    assert set(report.dev) == {"compiler@1.0.0"}
    assert report.problems == []


def test_an_npm_alias_is_checked_under_its_real_name(tmp_path):
    """`"my-lib": "npm:lib@1"` installs under the alias; the report names the package's own name."""
    app(tmp_path, dependencies={"my-lib": "npm:lib@1"})
    write_manifest(
        tmp_path / "node_modules" / "my-lib", name="lib", version="1.2.0", license="GPL-3.0-only"
    )
    [problem] = problems_for(tmp_path)
    assert problem.startswith("runtime package lib@1.2.0")


def test_a_private_package_inside_node_modules_is_still_checked(tmp_path):
    """`private` alone does not make a package ours: one installed in node_modules is checked."""
    app(tmp_path, dependencies={"git-dep": "1"})
    install(tmp_path, "git-dep", licence=None, private=True)
    [problem] = problems_for(tmp_path)
    assert problem.startswith("runtime package git-dep@1.0.0: licence '(none)'")


def test_an_exception_lets_a_hand_checked_package_pass(tmp_path):
    """A package in the exceptions passes while it reads the text the owner checked."""
    app(tmp_path, dependencies={"odd": "1"})
    install(tmp_path, "odd", licence="SEE LICENSE IN LICENSE")
    exceptions = {"odd": HandChecked("SEE LICENSE IN LICENSE", "MIT in LICENSE", "2026-12-14")}
    assert problems_for(tmp_path, exceptions) == []


def test_an_exception_for_other_text_fails(tmp_path):
    """An exception stops applying when the package's licence text changes."""
    app(tmp_path, dependencies={"odd": "1"})
    install(tmp_path, "odd", licence="GPL-3.0-only")
    exceptions = {"odd": HandChecked("SEE LICENSE IN LICENSE", "MIT in LICENSE", "2026-12-14")}
    [problem] = problems_for(tmp_path, exceptions)
    assert "now reads 'GPL-3.0-only'" in problem


def test_an_exception_for_a_package_not_installed_fails(tmp_path):
    """An exception for a package no longer in either set must be removed."""
    app(tmp_path, dependencies={"lib": "1"})
    install(tmp_path, "lib")
    exceptions = {"gone": HandChecked("UNKNOWN", "checked by hand", "2026-12-14")}
    assert problems_for(tmp_path, exceptions) == [
        "gone has a licence exception but is not installed"
    ]


def test_workspace_projects_finds_the_root_apps_and_packages(tmp_path):
    """The workspace's package.json files are the root's, `apps/*`'s and `packages/*`'s."""
    app(tmp_path)
    app(tmp_path / "apps" / "web")
    app(tmp_path / "packages" / "api-client")
    install(tmp_path, "not-ours")
    assert workspace_projects(tmp_path) == [
        tmp_path,
        tmp_path / "apps" / "web",
        tmp_path / "packages" / "api-client",
    ]
