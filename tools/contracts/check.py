"""Cross-runtime structural cases and observed consumer compatibility."""
from __future__ import annotations

import argparse
import copy
import hashlib
import importlib.util
import json
from pathlib import Path
import shutil
import sys
import re
from datetime import datetime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from typing import Literal
from functools import cache

sys.path.insert(0, str(Path(__file__).resolve().parent))
import generate as generation

PRODUCT = generation.PRODUCT
AJV = PRODUCT / "tools/contracts/ajv_batch.mjs"


def _evidence(path):
    directory = Path(path).resolve()
    directory.mkdir(parents=True, exist_ok=True)
    return directory


def _input(relative):
    path = PRODUCT / relative
    if path.resolve() != path or not path.is_file() or not path.is_relative_to(PRODUCT):
        raise ValueError("Fixture/schema path is missing or escaped candidate")
    return path


def fixture_index():
    registered = generation.registry()
    entries = json.loads((PRODUCT / "tests/fixtures/contracts/index.json").read_text())
    if isinstance(entries, dict):
        entries = entries["types"]
    names = [entry["name"] for entry in entries]
    if len(names) != len(set(names)) or set(names) != set(registered.TYPES):
        raise ValueError("Fixture index must exactly cover the frozen type registry")
    return entries


def _dto(adapter, value):
    from pydantic import ValidationError
    try:
        parsed = adapter.validate_json(json.dumps(value, ensure_ascii=False), strict=True)
        return {"valid": True, "error": [], "serialized": adapter.dump_python(parsed, mode="json")}
    except ValidationError as error:
        return {"valid": False, "error": error.errors(include_url=False, include_context=False)}
    except Exception as error:
        return {"valid": False, "error": [{"message": str(error)}], "validator_error": True}


@cache
def timezone_registry():
    """Identify the generated enum and require it to match the sole source."""
    from contracts.models.timezones import TIMEZONE_NAMES
    shared = json.loads((PRODUCT / "contracts/schemas/common.json").read_text())
    names = shared["$defs"]["Timezone"]["enum"]
    if names != list(TIMEZONE_NAMES):
        raise ValueError("Generated IANA-name registry differs from the sole source; regenerate")
    raw = json.dumps(names, ensure_ascii=False, separators=(",", ":")).encode("utf8")
    return {"source": "contracts/schemas/common.json#/$defs/Timezone/enum",
            "sha256": hashlib.sha256(raw).hexdigest(), "count": len(names)}


def _jsonschema(schema, value):
    from jsonschema import Draft202012Validator, FormatChecker
    try:
        generation._check_refs(schema)
        Draft202012Validator.check_schema(schema)
        checker = FormatChecker()
        @checker.checks("iana-timezone", raises=(ZoneInfoNotFoundError, ValueError))
        def iana_timezone(instance):
            if not isinstance(instance, str):
                return True
            ZoneInfo(instance)
            return True
        datetime_backend = "jsonschema optional RFC3339 checker"
        if "date-time" not in checker.checkers:
            # This frozen no-install environment lacks rfc3339_validator.
            # Register real calendar/time parsing through FormatChecker's API;
            # project Instants additionally require the source's UTC-Z pattern.
            @checker.checks("date-time", raises=(ValueError, OverflowError))
            def calendar_datetime(instance):
                if not isinstance(instance, str):
                    return True
                if re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}[Tt][0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]+)?(?:[Zz]|[+-](?:[01][0-9]|2[0-3]):[0-5][0-9])", instance) is None:
                    return False
                datetime.fromisoformat(instance[:-1] + "+00:00" if instance[-1:] in ("Z", "z") else instance)
                return True
            datetime_backend = "stdlib calendar/time parsing registered with FormatChecker; project UTC-Z Instant constraints"
        if "date" not in checker.checkers:
            raise RuntimeError("Frozen jsonschema environment lacks date checker")
        validator = Draft202012Validator(schema, format_checker=checker)
        errors = sorted(validator.iter_errors(value), key=lambda e: str(e.path))
        return {"valid": not errors, "date_time_backend": datetime_backend,
            "iana_timezone_backend": "stdlib zoneinfo registered with FormatChecker; host IANA database",
            "iana_timezone_registry": timezone_registry(),
            "error": [
            {"path": list(e.absolute_path), "message": e.message} for e in errors]}
    except Exception as error:
        return {"valid": False, "error": [{"message": str(error)}], "validator_error": True}


def _call(tool, args, evidence, name):
    result = generation.run_tool(tool, [str(arg) for arg in args], timeout=240)
    receipt = {"tool": tool, "args": [str(arg) for arg in args], "raw_exit": result.returncode,
               "stdout": result.stdout, "stderr": result.stderr}
    generation.write_json(evidence / name, receipt)
    return result


def _batch(entries, evidence, prefix="cross"):
    batch = evidence / f"{prefix}-ajv-input.json"
    generation.write_json(batch, entries)
    result = _call("node", [AJV, batch], evidence, f"{prefix}-ajv-command.json")
    try:
        rows = json.loads(result.stdout)
    except (json.JSONDecodeError, TypeError):
        rows = [{"name": entry["name"], "valid": False, "validator_error": True,
                 "error": [{"message": "Ajv batch process returned no JSON results", "raw_exit": result.returncode}]}
                for entry in entries]
    if [row["name"] for row in rows] != [entry["name"] for entry in entries]:
        raise ValueError("Ajv result identities/count do not match submitted batch")
    generation.write_json(evidence / f"{prefix}-ajv-results.json", rows)
    return rows


def _generated_package(directory):
    name = "_openbi_generated_" + hashlib.sha256(str(directory).encode()).hexdigest()[:16]
    spec = importlib.util.spec_from_file_location(name, directory / "__init__.py",
                                                 submodule_search_locations=[str(directory)])
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def cross_runtime_cases(evidence_dir):
    """Return exactly two structural cases per registered type (three engines)."""
    evidence = _evidence(evidence_dir)
    registered = generation.registry()
    initial_source = generation.source_digest()
    fixtures = fixture_index()
    requests = []
    rows = []
    for fixture in fixtures:
        name = fixture["name"]
        root = name in registered.ROOT_NAMES
        expected_schema = f"contracts/schemas/{generation.snake(name)}.json" if root else \
                          f"contracts/auxiliary/{name}.schema.json"
        if fixture["schema"] != expected_schema:
            raise ValueError("Schema leaf differs from frozen root/aux mapping")
        schema_path = _input(fixture["schema"])
        schema = json.loads(schema_path.read_text())
        current = generation.schema_for(name, registered.TYPES[name], root, "validation")
        if generation.json_bytes(schema) != generation.json_bytes(current):
            raise ValueError(f"Generated schema is stale for {name}; regenerate first")
        for outcome in ("valid", "invalid"):
            value_path = _input(fixture[outcome])
            value = json.loads(value_path.read_text())
            case_id = f"contract.{'ROOT' if root else 'AUX'}.{generation.snake(name) if root else name}.{outcome}"
            requests.append({"name": case_id, "schema": str(schema_path), "input_file": str(value_path)})
            rows.append({"case_id": case_id, "phase": "compatibility", "details": {
                "expected_valid": outcome == "valid", "type": name, "fixture": fixture[outcome],
                "schema": fixture["schema"], "schema_sha256": generation.digest(schema_path),
                "python_dto": _dto(registered.TYPES[name], value),
                "python_jsonschema": _jsonschema(schema, value)}})
    ajv = _batch(requests, evidence)
    for row, node in zip(rows, ajv, strict=True):
        details = row["details"]
        details["node_ajv2020"] = node
        engines = [details[key] for key in ("python_dto", "python_jsonschema", "node_ajv2020")]
        passed = all(engine["valid"] is details["expected_valid"] and not engine.get("validator_error")
                     for engine in engines)
        row["status"] = "PASS" if passed else "FAIL"
        details["raw_evidence"] = str(evidence / "cross-ajv-command.json")
    if generation.source_digest() != initial_source:
        raise RuntimeError("Sources changed during validation; results must be rerun")
    generation.write_json(evidence / "cross-runtime-cases.json", rows)
    timezone_boundary_cases(evidence / "timezone-boundaries")
    return rows


def timezone_boundary_cases(evidence_dir):
    """Supplement U03's format boundaries without changing the 238-case denominator."""
    from pydantic import ConfigDict, TypeAdapter
    from contracts.models.common import Timezone
    evidence = _evidence(evidence_dir)
    adapter = TypeAdapter(Timezone, config=ConfigDict(strict=True, regex_engine="python-re"))
    schema = adapter.json_schema()
    schema["$schema"] = generation.DRAFT
    schema["$id"] = "urn:openbi:format:iana-timezone:v1"
    if schema.get("format") != "iana-timezone":
        raise ValueError("Timezone source must export its actual IANA format constraint")
    values = [("UTC", True), ("Asia/Shanghai", True), ("Europe/Paris", True),
              ("Not/A_Zone", False), ("", False), ("utc", False),
              ("Asia/shanghai", False), ("+08:00", False)]
    node = _batch([{"name": f"timezone-{i}", "schema": schema, "input": value}
                                  for i, (value, _) in enumerate(values)], evidence, "timezone")
    rows = []
    for (value, expected), actual in zip(values, node, strict=True):
        details = {"input": value, "expected_valid": expected, "python_dto": _dto(adapter, value),
            "python_jsonschema": _jsonschema(schema, value), "node_ajv2020": actual,
            "boundary": "Validation uses the source's exact frozen IANA names. Node Intl conversion is separate; its observed Factory rejection remains preserved as a consumer conversion limitation.",
            "iana_timezone_registry": timezone_registry(),
            "raw_evidence": str(evidence / "timezone-ajv-command.json")}
        passed = all(details[key]["valid"] is expected and not details[key].get("validator_error")
                     for key in ("python_dto", "python_jsonschema", "node_ajv2020"))
        rows.append({"case_id": f"contract.U03.timezone.{len(rows)+1:02}", "status": "PASS" if passed else "FAIL",
                     "details": details})
    generation.write_json(evidence / "timezone-boundary-cases.json", rows)
    return rows


def compatibility_cases(evidence_dir):
    """Check deterministic generation, forward compatibility, and typed round trips."""
    evidence = _evidence(evidence_dir)
    registered = generation.registry()
    first = generation.generate(evidence / "clean-a")
    second = generation.generate(evidence / "clean-b")
    equal = first["files"] == second["files"] and first["source_hash"] == second["source_hash"] and \
            (evidence / "clean-a/generated/manifest.json").read_bytes() == \
            (evidence / "clean-b/generated/manifest.json").read_bytes()
    cases = [{"case_id": "deterministic_generation", "phase": "compatibility",
        "status": "PASS" if equal else "FAIL", "details": {
            "type_count": first["type_count"], "first_files": first["files"], "second_files": second["files"],
            "equal": equal, "first_evidence": str(evidence / "clean-a"), "second_evidence": str(evidence / "clean-b")}}]

    # A prospective new producer accepts an enum member the old v1 rejects.
    fixtures = fixture_index()
    fixture = next(entry for entry in fixtures if entry["name"] == "RequestProposal")
    original = json.loads(_input(fixture["valid"]).read_text())
    changed_input = {**original, "operator": "median"}
    old_adapter = registered.TYPES["RequestProposal"]
    old_schema = generation.schema_for("RequestProposal", old_adapter, True, "validation")
    evolved_schema = copy.deepcopy(old_schema)
    evolved_schema["$id"] += ":compatibility-evolved"
    enum = evolved_schema["properties"]["operator"]["enum"]
    if "median" in enum:
        raise ValueError("Compatibility probe must use a previously unknown enum")
    enum.append("median")
    from pydantic import TypeAdapter, create_model
    base = registered._SOURCE_TYPES["RequestProposal"]
    Evolved = create_model("EvolvedRequestProposal", __base__=base,
                          operator=(Literal[tuple(enum)], ...))
    old = {"python_dto": _dto(old_adapter, changed_input),
           "python_jsonschema": _jsonschema(old_schema, changed_input)}
    changed = {"python_dto": _dto(TypeAdapter(Evolved), changed_input),
               "python_jsonschema": _jsonschema(evolved_schema, changed_input)}
    enum_dir = evidence / "enum"
    enum_dir.mkdir()
    for name, schema in (("old", old_schema), ("changed", evolved_schema)):
        generation.write_json(enum_dir / f"{name}.schema.json", schema)
    node = _batch([
        {"name": "old", "schema": str(enum_dir / "old.schema.json"), "input": changed_input},
        {"name": "changed", "schema": str(enum_dir / "changed.schema.json"), "input": changed_input}], evidence, "enum")
    old["node_ajv2020"], changed["node_ajv2020"] = node
    ts_entries = []
    fixtures_to_compile = []
    for label in ("old", "changed"):
        directory = enum_dir / label
        directory.mkdir()
        ts_entries.append({"name": "RequestProposal", "schema": str(enum_dir / f"{label}.schema.json"),
                           "output": str(directory / "RequestProposal.ts")})
        source = 'import type { RequestProposal } from "./RequestProposal.js";\n'
        if label == "old":
            source += "// @ts-expect-error a new enum member must be rejected by the old consumer\n"
        source += f"const changed = {json.dumps(changed_input, ensure_ascii=False)} satisfies RequestProposal;\n"
        path = directory / "check.ts"
        path.write_text(source)
        fixtures_to_compile.append(path)
        if label == "old":
            (directory / "unsuppressed.ts").write_text(source.replace(
                "// @ts-expect-error a new enum member must be rejected by the old consumer\n", ""))
    ts_manifest = enum_dir / "typescript-input.json"
    generation.write_json(ts_manifest, ts_entries)
    generator = _call("node", [PRODUCT / "tools/contracts/generate.mjs", ts_manifest],
                      evidence, "enum-typescript-generate.json")
    compiler = _call("pnpm", ["exec", "tsc", *generation.TS_OPTIONS, *fixtures_to_compile],
                     evidence, "enum-typescript-compile.json")
    rejected = _call("pnpm", ["exec", "tsc", *generation.TS_OPTIONS,
                     enum_dir / "old/unsuppressed.ts"], evidence, "enum-typescript-unsuppressed.json")
    engines = ("python_dto", "python_jsonschema", "node_ajv2020")
    enum_pass = all(not old[key]["valid"] and not old[key].get("validator_error") and changed[key]["valid"]
                    and not changed[key].get("validator_error") for key in engines) and \
                generator.returncode == 0 and compiler.returncode == 0 and \
                rejected.returncode != 0 and "TS" in rejected.stdout
    cases.append({"case_id": "forward_compatibility", "phase": "compatibility",
        "status": "PASS" if enum_pass else "FAIL", "details": {
            "change": "RequestProposal.operator adds prospective median", "old_consumer": old,
            "new_consumer": changed, "typescript_compile_exit": compiler.returncode,
            "typescript_unsuppressed_exit": rejected.returncode,
            "policy": "An actual incompatible enum change requires a new schema major; this is a temporary probe."}})

    generated = _generated_package(evidence / "clean-a/generated/python/openbi_contracts")
    if set(generated.TYPES) != set(registered.TYPES):
        raise ValueError("Generated Python public type registry differs from the source")
    required_aliases = {name: hasattr(generated, name) for name in ("ID", "Action", "NonNegativeInt")}
    roundtrips = []
    for fixture in fixtures:
        original = json.loads(_input(fixture["valid"]).read_text())
        adapter = generated.TYPES[fixture["name"]]
        first_dto = _dto(adapter, original)
        serialized = first_dto.get("serialized")
        second_dto = _dto(adapter, serialized) if first_dto["valid"] else {"valid": False}
        roundtrips.append({"name": fixture["name"], "valid": first_dto["valid"] and second_dto["valid"] and
                           serialized == original and second_dto.get("serialized") == original,
                           "first": first_dto, "readback": second_dto})
    roundtrip_pass = all(row["valid"] for row in roundtrips) and all(required_aliases.values())
    generation.write_json(evidence / "dto-roundtrip.json", roundtrips)
    cases.append({"case_id": "typed_round_trip", "phase": "compatibility",
        "status": "PASS" if roundtrip_pass else "FAIL", "details": {
            "count": len(roundtrips), "roundtrips": roundtrips, "shared_alias_exports": required_aliases,
            "consumer_path": "generated/python/openbi_contracts (independent package import)",
            "raw_evidence": str(evidence / "dto-roundtrip.json")}})
    matrix = {"format_version": 1, "source_hash": generation.source_digest(),
              "consumer_abi": "1.0.0", "observed_cases": cases,
              "status": "PASS" if all(case["status"] == "PASS" for case in cases) else "FAIL",
              "evidence_root": str(evidence)}
    generation.write_json(evidence / "matrix.json", matrix)
    return cases


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--evidence-dir", required=True)
    parser.add_argument("--compatibility", action="store_true")
    args = parser.parse_args()
    rows = cross_runtime_cases(Path(args.evidence_dir) / "cross")
    if args.compatibility:
        rows.extend(compatibility_cases(Path(args.evidence_dir) / "compatibility"))
    generation.write_json(Path(args.evidence_dir) / "cases.json", rows)
    failures = [row["case_id"] for row in rows if row["status"] != "PASS"]
    print(json.dumps({"planned": len(rows), "passed": len(rows)-len(failures), "failures": failures}))
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
