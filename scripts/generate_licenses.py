#!/usr/bin/env python3
"""Inventory installed Python runtime and web production dependencies."""
import argparse
from collections import deque
from importlib import metadata
import json
from pathlib import Path
import re
import tomllib

from packaging.requirements import Requirement
from packaging.utils import canonicalize_name

ROOT = Path(__file__).resolve().parents[1]
LEGAL = re.compile(r"^(?:licen[cs]e|copying|notice|copyright)(?:[._-].*)?$", re.I)


def python_packages():
    project = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]
    pending = deque((Requirement(raw), "") for raw in project["dependencies"])
    found = {}
    visited = set()
    while pending:
        req, extra = pending.popleft()
        if req.marker and not req.marker.evaluate({"extra": extra}):
            continue
        key = canonicalize_name(req.name)
        dist = metadata.distribution(req.name)
        if not req.specifier.contains(dist.version, prereleases=True):
            raise ValueError(f"{dist.name} {dist.version} does not satisfy {req}")
        if key not in found:
            info = dist.metadata
            declared = info.get("License-Expression") or info.get("License")
            if not declared:
                declared = ", ".join(line.removeprefix("License :: ") for line in
                                     info.get_all("Classifier", []) if line.startswith("License :: "))
            texts = {}
            for path in dist.files or ():
                if len(path.parts) >= 2 and path.parts[0].endswith(".dist-info"):
                    if path.parts[1] == "licenses" or LEGAL.fullmatch(path.name):
                        texts[str(path)] = dist.locate_file(path).read_text(encoding="utf-8")
            found[key] = (dist.name, dist.version, declared, texts)
        for selected in {"", *req.extras}:
            if (key, selected) not in visited:
                visited.add((key, selected))
                pending.extend((Requirement(raw), selected) for raw in dist.requires or ())
    return sorted(found.values(), key=lambda row: row[0].lower())


def installed_web_package(name, parent):
    for directory in (parent, *parent.parents):
        candidate = directory / "node_modules" / name / "package.json"
        if candidate.is_file():
            return candidate.resolve()
    raise FileNotFoundError(f"Missing installed web dependency {name} from {parent}")


def web_packages():
    web = ROOT / "web"
    manifest = json.loads((web / "package.json").read_text())
    pending = deque((name, web) for name in manifest["dependencies"])
    visited = set()
    found = {}
    while pending:
        name, parent = pending.popleft()
        path = installed_web_package(name, parent)
        if path in visited:
            continue
        visited.add(path)
        info = json.loads(path.read_text())
        declared = info.get("license")
        if isinstance(declared, dict):
            declared = declared.get("type")
        if declared is not None and not isinstance(declared, str):
            declared = json.dumps(declared, sort_keys=True)
        texts = {file.name: file.read_text(encoding="utf-8") for file in sorted(path.parent.iterdir())
                 if file.is_file() and LEGAL.fullmatch(file.name)}
        found[info["name"], info["version"]] = (info["name"], info["version"], declared, texts)
        for group in ("dependencies", "peerDependencies", "optionalDependencies"):
            for dependency in info.get(group, {}):
                optional = group == "optionalDependencies" or (
                    group == "peerDependencies" and
                    info.get("peerDependenciesMeta", {}).get(dependency, {}).get("optional"))
                try:
                    installed_web_package(dependency, path.parent)
                except FileNotFoundError:
                    if not optional:
                        raise
                else:
                    pending.append((dependency, path.parent))
    return [found[key] for key in sorted(found)]


def table_text(value):
    return " ".join(str(value).split()).replace("|", "\\|").replace("<", "&lt;").replace(">", "&gt;")


def generate(output):
    rows = {"Python runtime": python_packages(), "Web production dependencies": web_packages()}
    chunks = [
        "# Third-party licenses\n",
        "This inventory records the license declarations in installed package metadata. "
        "It covers Python runtime dependencies distributed with the container and the web production "
        "dependencies available to the bundled frontend. Operating-system packages carry their notices "
        "in the base image and are outside this inventory.\n",
    ]
    for heading, packages in rows.items():
        chunks += [f"## {heading}\n", "| Package | Version | Declared license |",
                   "| --- | --- | --- |"]
        for name, version, declared, _ in packages:
            # Older Core Metadata may supply the entire license in the License field.
            if declared and ("\n" in declared.strip() or len(declared) > 180):
                declared = "License text in package metadata (see below)"
            chunks.append(f"| {name} | {version} | {table_text(declared or 'Undeclared')} |")
        chunks.append("")
    chunks.append("## Distributed license and notice texts\n")
    for packages in rows.values():
        for name, version, declared, texts in packages:
            if declared and ("\n" in declared.strip() or len(declared) > 180):
                texts = {"License metadata": declared, **texts}
            if texts:
                chunks.append(f"### {name} {version}\n")
                for filename, contents in texts.items():
                    # Indented code blocks preserve the upstream notices verbatim.
                    chunks.append(f"{filename}\n")
                    chunks.extend("    " + line for line in contents.strip().splitlines())
                    chunks.append("")
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text("\n".join(chunks), encoding="utf-8")
    return {name: len(items) for name, items in rows.items()}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "THIRD_PARTY_LICENSES.md")
    print(json.dumps(generate(parser.parse_args().output)))
