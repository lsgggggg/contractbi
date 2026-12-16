"""Generate contract schemas and consumers from the sole Pydantic source."""
from __future__ import annotations

import argparse
import hashlib
import importlib
import json
from pathlib import Path
import re
import sys
import subprocess
from tempfile import TemporaryDirectory
from typing import get_args, get_origin

PRODUCT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PRODUCT))
DRAFT = "https://json-schema.org/draft/2020-12/schema"
GENERATED_HEADER = "# GENERATED from contracts/models; DO NOT EDIT.\n"
TS_OPTIONS = ["--noEmit", "--strict", "--exactOptionalPropertyTypes",
              "--noUncheckedIndexedAccess", "--skipLibCheck", "--target", "ES2022",
              "--module", "NodeNext", "--moduleResolution", "NodeNext"]
def run_tool(tool, args, *, timeout=240):
    return subprocess.run([tool, *map(str, args)], cwd=PRODUCT, timeout=timeout,
                          capture_output=True, text=True)


def registry():
    return importlib.import_module("contracts.models.registry")


def snake(name):
    return re.sub(r"([a-z0-9])([A-Z])", r"\1_\2",
                  re.sub(r"(.)([A-Z][a-z]+)", r"\1_\2", name)).lower()


def json_bytes(value):
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2) + "\n").encode("utf8")


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(json_bytes(value))


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def source_files():
    source = PRODUCT / "contracts/models"
    return sorted(source.rglob("*.py"))


def source_digest():
    h = hashlib.sha256()
    for path in source_files():
        name = path.relative_to(PRODUCT / "contracts/models").as_posix().encode()
        data = path.read_bytes()
        h.update(len(name).to_bytes(8, "big") + name + len(data).to_bytes(8, "big") + data)
    return h.hexdigest()


def strip_discriminator(schema):
    """Drop OpenAPI-only optimization metadata; keep JSON Schema constraints."""
    if isinstance(schema, list):
        return [strip_discriminator(value) for value in schema]
    if not isinstance(schema, dict):
        return schema
    result = {}
    for key, value in schema.items():
        if key == "discriminator":
            continue
        if key in ("const", "enum", "default", "examples"):
            result[key] = value
        elif key in ("properties", "$defs", "patternProperties", "dependentSchemas"):
            result[key] = {name: strip_discriminator(child) for name, child in value.items()}
        else:
            result[key] = strip_discriminator(value)
    return result


def schema_for(name, adapter, root, mode):
    schema = strip_discriminator(adapter.json_schema(mode=mode))
    schema.update({"$schema": DRAFT,
                   "$id": f"urn:openbi:{'contract' if root else 'auxiliary'}:{snake(name) if root else name}:v1"})
    return schema


def common_schema(mode):
    """Publish shared strict primitives/structures as bundled local $defs."""
    from pydantic import BaseModel, ConfigDict, TypeAdapter
    common = importlib.import_module("contracts.models.common")
    names = ("ID", "Hash", "DecimalText", "Date", "Instant", "Timezone", "Int",
        "NonNegativeInt", "PositiveInt", "Text", "Title", "ShortText", "RequestText",
        "Action", "LogicalType", "Display", "Locale", "JsonScalar", "AbsolutePath",
        "RelativePath", "HTTPSURL", "Provenance", "VersionPins", "FieldRef", "EvidenceRef",
        "ParamValue", "Predicate", "TimeWindow", "ColumnSpec", "Completeness", "OutputRefs",
        "ErrorInfo", "BudgetReceipt", "SafeContext", "EvidenceKind", "ErrorCode")
    definitions = {}
    for name in names:
        annotation = getattr(common, name)
        adapter = TypeAdapter(annotation) if isinstance(annotation, type) and issubclass(annotation, BaseModel) else \
                  TypeAdapter(annotation, config=ConfigDict(strict=True, regex_engine="python-re"))
        schema = strip_discriminator(adapter.json_schema(mode=mode))
        nested = schema.pop("$defs", {})
        for key, value in nested.items():
            if key in definitions and definitions[key] != value:
                raise ValueError(f"Shared $defs collision: {key}")
            definitions[key] = value
        if name in definitions and definitions[name] != schema:
            raise ValueError(f"Shared named schema collision: {name}")
        definitions[name] = schema
    return {"$schema": DRAFT, "$id": "urn:openbi:contract:common:v1",
            "title": "OpenBI shared definitions", "type": "object", "properties": {},
            "additionalProperties": False, "$defs": definitions}


def _check_refs(value):
    if isinstance(value, list):
        for item in value:
            _check_refs(item)
    elif isinstance(value, dict):
        if "$ref" in value and not value["$ref"].startswith("#"):
            raise ValueError("Only bundled local $ref is allowed")
        for item in value.values():
            _check_refs(item)


def generated_init():
    return GENERATED_HEADER + '''"""Generated public contract types and shared aliases."""
from .common import *
from .roots import *
from .auxiliary import *
from .registry import ROOT_NAMES, AUX_NAMES, TYPES, adapter

__all__ = list(ROOT_NAMES + AUX_NAMES) + [
    "TYPES", "adapter", "ID", "Hash", "DecimalText", "Date", "Instant",
    "Timezone", "Int", "NonNegativeInt", "PositiveInt", "Text", "Title",
    "ShortText", "RequestText", "Action", "LogicalType", "Display", "Locale",
    "JsonScalar", "AbsolutePath", "RelativePath", "HTTPSURL",
]
'''


def generic_parameterization(registered, name):
    if name not in ("ServiceResult", "PlanResult"):
        return None
    source = registered._SOURCE_TYPES[name]
    origin, arguments = get_origin(source), get_args(source)
    parameters = getattr(origin, "__type_params__", ())
    if getattr(origin, "__name__", None) != name or len(arguments) != 1 or len(parameters) != 1:
        raise ValueError(f"Unsupported source generic parameterization: {name}")
    return {"source_alias": name, "parameter": parameters[0].__name__, "default": arguments[0].__name__}


def generic_consumer_fixture():
    fixtures = json.loads((PRODUCT / "tests/fixtures/contracts/index.json").read_text())
    values = {entry["name"]: json.loads((PRODUCT / entry["valid"]).read_text()) for entry in fixtures}
    json_value = lambda name: json.dumps(values[name], ensure_ascii=False)
    lines = ["/* GENERATED typed consumer checks; DO NOT EDIT. */",
        'import type { ServiceResult, PlanResult, FactSet, PlanningOutput } from "./index.js";',
        f'const goodService: ServiceResult<FactSet> = {{kind:"ok",value:{json_value("FactSet")}}};',
        f'const defaultService: ServiceResult = {{kind:"ok",value:{json_value("CommitReceipt")}}};',
        f'const goodPlan: PlanResult<PlanningOutput> = {{kind:"ok",value:{json_value("PlanningOutput")}}};',
        f'const defaultPlan: PlanResult = {{kind:"ok",value:{json_value("PlanningOutput")}}};',
        "// @ts-expect-error ServiceResult<FactSet> cannot accept CommitReceipt",
        f'const wrongService: ServiceResult<FactSet> = {{kind:"ok",value:{json_value("CommitReceipt")}}};',
        "// @ts-expect-error PlanResult<PlanningOutput> cannot accept FactSet",
        f'const wrongPlan: PlanResult<PlanningOutput> = {{kind:"ok",value:{json_value("FactSet")}}};',
        "// @ts-expect-error ServiceResult has no unsupported branch",
        f'const wrongBranch: ServiceResult<FactSet> = {{kind:"unsupported",error:{json_value("ErrorInfo")}}};',
        f'const errorPlan: PlanResult<PlanningOutput> = {{kind:"error",error:{json_value("ErrorInfo")}}};',
        f'const clarificationPlan: PlanResult<PlanningOutput> = {{kind:"clarification",value:{json_value("ClarificationSet")}}};',
        "type IsAny<T> = 0 extends (1 & T) ? true : false;",
        'const serviceTyped: IsAny<Extract<ServiceResult<FactSet>, {kind:"ok"}>["value"]> = false;',
        'const planTyped: IsAny<Extract<PlanResult<PlanningOutput>, {kind:"ok"}>["value"]> = false;']
    return "\n".join(lines) + "\n"


def packaged_contract_manifest(root):
    paths = sorted(path for directory in ("schemas", "auxiliary")
                   for path in (root / "contracts" / directory).rglob("*.json")
                   if path.is_file())
    files = [{"path": path.relative_to(root).as_posix(), "sha256": digest(path)} for path in paths]
    canonical = json.dumps(files, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    return {"format_version": 1, "scope": "Packaged contract schemas and examples",
            "algorithm": "SHA-256 of canonical JSON inventory, sorted by path.",
            "contract_hash": "sha256:" + hashlib.sha256(canonical).hexdigest(), "files": files}


def generate(output_root):
    """Generate schemas, client types, and an inventory of their hashes."""
    root = Path(output_root).resolve()
    root.mkdir(parents=True, exist_ok=True)
    if root != PRODUCT and any(root.iterdir()):
        raise ValueError("Use the source checkout or an empty output directory")
    initial_source = source_digest()
    registered = registry()
    roots = set(registered.ROOT_NAMES)
    files = []
    schemas = []
    entries = []
    from jsonschema import Draft202012Validator
    validation_common = common_schema("validation")
    serialization_common = common_schema("serialization")
    if json_bytes(validation_common) != json_bytes(serialization_common):
        raise ValueError("Validation/serialization schema drift: common definitions")
    _check_refs(validation_common)
    Draft202012Validator.check_schema(validation_common)
    common_relative = Path("contracts/schemas/common.json")
    write_json(root / common_relative, validation_common)
    files.append(common_relative.as_posix())
    schemas.append({"name": "CommonDefinitions", "group": "COMMON", "path": common_relative.as_posix(),
        "$id": validation_common["$id"],
        "validation_sha256": hashlib.sha256(json_bytes(validation_common)).hexdigest(),
        "serialization_sha256": hashlib.sha256(json_bytes(serialization_common)).hexdigest()})
    for name, adapter in registered.TYPES.items():
        validation = schema_for(name, adapter, name in roots, "validation")
        serialization = schema_for(name, adapter, name in roots, "serialization")
        if json_bytes(validation) != json_bytes(serialization):
            raise ValueError(f"Validation/serialization schema drift: {name}")
        _check_refs(validation)
        Draft202012Validator.check_schema(validation)
        relative = Path("contracts/schemas") / f"{snake(name)}.json" if name in roots else \
                   Path("contracts/auxiliary") / f"{name}.schema.json"
        target = root / relative
        write_json(target, validation)
        files.append(relative.as_posix())
        schemas.append({"name": name, "group": "ROOT" if name in roots else "AUX",
            "path": relative.as_posix(), "$id": validation["$id"],
            "validation_sha256": hashlib.sha256(json_bytes(validation)).hexdigest(),
            "serialization_sha256": hashlib.sha256(json_bytes(serialization)).hexdigest()})
        output = root / "generated/typescript" / f"{name}.ts"
        output.parent.mkdir(parents=True, exist_ok=True)
        entry = {"name": name, "schema": str(target), "output": str(output)}
        generic = generic_parameterization(registered, name)
        if generic:
            entry["generic"] = generic
        entries.append(entry)
        files.append(output.relative_to(root).as_posix())

    python_dirs = (root / "generated/python/openbi_contracts", root / "src/openbi/domain/contracts")
    for directory in python_dirs:
        directory.mkdir(parents=True, exist_ok=True)
        for source in source_files():
            relative = source.relative_to(PRODUCT / "contracts/models")
            target = directory / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            if relative.as_posix() == "__init__.py":
                target.write_text(generated_init())
            else:
                target.write_text(GENERATED_HEADER + source.read_text())
            files.append(target.relative_to(root).as_posix())
    index = root / "generated/typescript/index.ts"
    index.write_text("/* GENERATED from contracts/models; DO NOT EDIT. */\n" +
        "".join(f'export type {{ {name} }} from "./{name}.js";\n' for name in registered.TYPES))
    files.append(index.relative_to(root).as_posix())
    generic_fixture = root / "generated/typescript/generic-consumer-check.ts"
    generic_fixture.write_text(generic_consumer_fixture())
    files.append(generic_fixture.relative_to(root).as_posix())

    with TemporaryDirectory(prefix="contractbi-schemas-") as directory:
        manifest = Path(directory) / "typescript-input.json"
        write_json(manifest, entries)
        result = run_tool("node", [PRODUCT / "tools/contracts/generate.mjs", manifest])
        if result.returncode:
            raise RuntimeError(f"TypeScript generation failed: {result.stderr}")
        result = run_tool("pnpm", ["exec", "tsc", *TS_OPTIONS, index, generic_fixture])
        if result.returncode:
            raise RuntimeError(f"TypeScript compile failed: {result.stdout}{result.stderr}")
    if source_digest() != initial_source:
        raise RuntimeError("Contract source changed during generation")
    from check_openapi import build_local_openapi
    http_registry = json.loads((PRODUCT / "contracts/http/operations.json").read_text())
    http_output = root / "generated/http/openapi.contract.json"
    write_json(http_output, build_local_openapi(http_registry))
    files.append(http_output.relative_to(root).as_posix())
    hashes = [{"path": path, "sha256": digest(root / path)} for path in sorted(files)]
    result = {"format_version": 1, "source_hash": initial_source,
              "root_count": len(roots), "aux_count": len(registered.AUX_NAMES),
              "type_count": len(registered.TYPES), "schemas": schemas, "files": hashes,
              "generic_types": {name: generic_parameterization(registered, name)
                                for name in ("ServiceResult", "PlanResult")},
              "generic_limit": "Published runtime schemas validate the registered concrete defaults only; TS generics require the matching payload runtime adapter at each API boundary."}
    write_json(root / "generated/manifest.json", result)
    if root == PRODUCT:
        write_json(root / "contracts/contract-manifest.json", packaged_contract_manifest(root))
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output-root", default=str(PRODUCT))
    parser.add_argument("--report")
    args = parser.parse_args()
    result = generate(args.output_root)
    if args.report:
        write_json(Path(args.report), result)
    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    sys.exit(main())
