"""Validate the HTTP operation registry and supplied application OpenAPI.

This tool does not import/create an ASGI app, inspect framework route internals,
start a server, or claim runtime response/authorization behavior from a schema-only check.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re
import sys
from typing import TypeAlias, cast

from pydantic import TypeAdapter

PRODUCT = Path(__file__).resolve().parents[2]
sys.dont_write_bytecode = True
sys.path.insert(0, str(PRODUCT))
from contracts.models import common
from contracts.models.registry import TYPES

JSON: TypeAlias = None | bool | int | str | list["JSON"] | dict[str, "JSON"]
JSONObject: TypeAlias = dict[str, JSON]
REGISTRY_FILE = PRODUCT / "contracts/http/operations.json"
GENERATED_OPENAPI = PRODUCT / "generated/http/openapi.contract.json"
WORKSPACE = "/api/v1/workspaces/{workspace_id}"
EXPECTED_ROUTES = frozenset({
    ("GET", "/health/live"), ("GET", "/health/ready"), ("GET", "/capabilities"),
    ("POST", "/session/local"), ("POST", "/session/synthetic"),
    ("GET", WORKSPACE + "/catalog/releases/{id}"), ("POST", WORKSPACE + "/connections"),
    ("GET", WORKSPACE + "/sources/{id}/snapshots/{snapshot_id}"),
    ("POST", WORKSPACE + "/imports"), ("POST", WORKSPACE + "/catalog/releases"),
    ("POST", WORKSPACE + "/requests"), ("GET", WORKSPACE + "/jobs/{id}"),
    ("GET", WORKSPACE + "/jobs/{id}/events"),
    ("GET", WORKSPACE + "/jobs/{id}/clarifications/{clarification_id}"),
    ("POST", WORKSPACE + "/jobs/{id}/clarifications"), ("POST", WORKSPACE + "/jobs/{id}/cancel"),
    ("GET", WORKSPACE + "/results/{id}"), ("GET", WORKSPACE + "/facts/{id}"),
    ("GET", WORKSPACE + "/query-evidence/{id}"), ("GET", WORKSPACE + "/dashboards/{id}"),
    ("GET", WORKSPACE + "/dashboards/{id}/versions"),
    ("GET", WORKSPACE + "/dashboards/{id}/versions/{vid}"),
    ("POST", WORKSPACE + "/dashboards/{id}/edits"), ("POST", WORKSPACE + "/dashboards/{id}/refresh"),
})
EXPECTED_MANAGEMENT = frozenset({"workspace.create", "resource.register", "session.create", "data.import",
                                 "catalog.inspect", "catalog.confirm", "catalog.publish", "policy.publish"})
IDEMPOTENT = frozenset({"request_create", "job_clarify", "job_cancel", "dashboard_edit", "dashboard_refresh"})
OWNERS = frozenset({"contracts", "storage", "onboarding", "execution", "application", "runtime", "web"})
AUTH_MODES = frozenset({
    "existing_local_owner_demo_only", "one_time_local_bootstrap", "public_health",
    "session_current_acl", "session_current_acl_fingerprint", "session_document_acl",
    "session_document_acl_and_binding", "session_document_head_current_acl",
    "session_document_version_acl_and_binding", "session_job_acl", "session_job_acl_each_batch",
    "session_job_owner", "session_job_owner_current_acl", "session_local_admin",
})


def obj(value: JSON) -> JSONObject:
    if not isinstance(value, dict):
        raise ValueError("invalid_contract: expected an object")
    return value


def local_pointer(document: JSONObject, ref: str) -> JSON:
    if ref == "#":
        return document
    if not ref.startswith("#/"):
        raise ValueError("invalid_contract: only local schema references are permitted")
    current: JSON = document
    for token in ref[2:].split("/"):
        key = token.replace("~1", "/").replace("~0", "~")
        if not isinstance(current, dict) or key not in current:
            raise ValueError("invalid_contract: dangling local reference " + ref)
        current = current[key]
    return current


def validate_refs(document: JSONObject) -> int:
    found = 0
    def walk(value: JSON) -> None:
        nonlocal found
        if isinstance(value, list):
            for item in value:
                walk(item)
        elif isinstance(value, dict):
            if "$ref" in value:
                ref = value["$ref"]
                if not isinstance(ref, str):
                    raise ValueError("invalid_contract: non-string schema reference")
                local_pointer(document, ref)
                found += 1
            for nested in value.values():
                walk(nested)
    walk(document)
    return found


def schema_for(name: str) -> JSONObject:
    if name in TYPES:
        return cast(JSONObject, TYPES[name].json_schema())
    if name in ("ID", "Int", "NonNegativeInt", "ShortText"):
        return cast(JSONObject, TypeAdapter(getattr(common, name)).json_schema())
    raise ValueError("invalid_contract: unregistered DTO/type " + name)


def reachable_properties(document: JSONObject) -> set[str]:
    keys: set[str] = set()
    visited: set[str] = set()
    def walk(value: JSON) -> None:
        if isinstance(value, list):
            for item in value:
                walk(item)
        elif isinstance(value, dict):
            ref = value.get("$ref")
            if isinstance(ref, str) and ref not in visited:
                visited.add(ref)
                walk(local_pointer(document, ref))
            properties = value.get("properties")
            if isinstance(properties, dict):
                keys.update(properties)
                for nested in properties.values():
                    walk(nested)
            for key, nested in value.items():
                if key not in ("$defs", "properties", "$ref"):
                    walk(nested)
    walk(document)
    return keys


def validate_registry(registry: JSONObject) -> dict[str, object]:
    if registry.get("schema_version") != "openbi/http_operations/v1" or registry.get("format_version") != 1:
        raise ValueError("invalid_contract: unknown HTTP registry version")
    operations = cast(list[JSON], registry["operations"])
    management = cast(list[JSON], registry["management_operations"])
    routes: set[tuple[str, str]] = set()
    identifiers: set[str] = set()
    used_types: set[str] = set()
    response_types: set[str] = set()
    boundary = obj(registry["public_boundary"])
    excluded_types = set(cast(list[str], boundary["excluded_response_types"]))
    excluded_fields = set(cast(list[str], boundary["excluded_response_fields"]))
    common_errors = obj(registry["common_errors"])
    for raw in operations:
        operation = obj(raw)
        name, method, path = (cast(str, operation[k]) for k in ("operation_id", "method", "path"))
        if name in identifiers or (method, path) in routes:
            raise ValueError("invalid_contract: duplicate HTTP operation")
        identifiers.add(name); routes.add((method, path))
        if operation["owner"] not in OWNERS:
            raise ValueError("invalid_contract: unknown operation owner")
        params = cast(list[str], operation["path_parameters"])
        if params != re.findall(r"\{([^{}]+)\}", path) or len(params) != len(set(params)):
            raise ValueError("invalid_contract: route parameter mismatch")
        if params:
            used_types.add("ID")
        request = operation["request_type"]
        if method == "GET" and request is not None or method == "POST" and not isinstance(request, str):
            raise ValueError("invalid_contract: request body declaration mismatch")
        if isinstance(request, str):
            used_types.add(request)
        response = cast(str, operation["response_type"])
        if response in excluded_types:
            raise ValueError("invalid_contract: internal DTO registered as HTTP output")
        used_types.add(response); response_types.add(response)
        statuses = cast(list[int], operation["error_statuses"])
        overrides = obj(operation.get("error_response_overrides", {}))
        if type(operation["success_status"]) is not int or not 200 <= cast(int, operation["success_status"]) < 300:
            raise ValueError("invalid_contract: invalid success status")
        for status in statuses:
            key = str(status)
            if key not in common_errors and key not in overrides:
                raise ValueError("invalid_contract: unregistered error status")
            type_name = cast(str, overrides.get(key, common_errors.get(key)))
            used_types.add(type_name); response_types.add(type_name)
        auth = obj(operation["auth"])
        if auth["mode"] not in AUTH_MODES:
            raise ValueError("invalid_contract: unregistered authentication mode")
        if auth["action"] not in (None, "read", "query", "edit", "admin"):
            raise ValueError("invalid_contract: unregistered authorization action")
        if path.startswith(WORKSPACE) and (not auth["cookie"] or auth["action"] is None):
            raise ValueError("invalid_contract: workspace route lacks authorization")
        if method == "POST" and name != "session_local" and not (auth["cookie"] and auth["csrf"] and auth["host_origin"]):
            raise ValueError("invalid_contract: mutation lacks CSRF/Host/Origin protection")
        idem = operation["idempotency"]
        if (idem is not None) != (name in IDEMPOTENT):
            raise ValueError("invalid_contract: incorrect idempotency declaration")
        if idem is not None and obj(idem).get("required") is not True:
            raise ValueError("invalid_contract: mandatory idempotency header is optional")
        for parameter in cast(list[JSON], operation["query_parameters"]):
            used_types.add(cast(str, obj(parameter)["type"]))
        for header in cast(list[JSON], operation.get("headers", [])):
            used_types.add(cast(str, obj(header)["type"]))
    if routes != EXPECTED_ROUTES or len(operations) != 24:
        raise ValueError("invalid_contract: frozen 24-route surface mismatch")
    if type(registry.get("operation_count")) is not int or registry["operation_count"] != len(operations):
        raise ValueError("invalid_contract: HTTP operation count mismatch")
    clarify = next((obj(raw) for raw in operations if obj(raw)["operation_id"] == "job_clarify"), None)
    if clarify is None:
        raise ValueError("invalid_contract: missing clarification answer operation")
    read = next((obj(raw) for raw in operations if obj(raw)["operation_id"] == "job_clarification_read"), None)
    if read is None or (read["method"], read["path"], read["owner"], read["response_type"], read["success_status"]) != (
            "GET", WORKSPACE + "/jobs/{id}/clarifications/{clarification_id}", "application", "ClarificationSet", 200):
        raise ValueError("invalid_contract: clarification read binding differs from E5")
    read_auth, answer_auth = obj(read["auth"]), obj(clarify["auth"])
    if any(read_auth[key] != answer_auth[key] for key in ("mode", "action", "cookie")) or \
            read_auth["csrf"] is not False or read_auth["host_origin"] is not False:
        raise ValueError("invalid_contract: clarification read authorization differs from E5 GET convention")
    if read["error_statuses"] != [403, 404, 409, 422, 503]:
        raise ValueError("invalid_contract: clarification read error status surface differs from E5")
    seen_management: set[str] = set()
    for raw in management:
        operation = obj(raw)
        identifier = cast(str, operation["operation"])
        if identifier in seen_management:
            raise ValueError("invalid_contract: duplicate admin IPC operation")
        seen_management.add(identifier)
        if operation["owner"] not in OWNERS:
            raise ValueError("invalid_contract: unknown admin operation owner")
        used_types.update([cast(str, operation["request_type"]), cast(str, operation["response_type"])])
    if seen_management != EXPECTED_MANAGEMENT or len(management) != 8:
        raise ValueError("invalid_contract: fixed admin operation surface mismatch")
    if obj(registry["management_transport"]).get("offline_sqlite_writer") is not False:
        raise ValueError("invalid_contract: admin IPC would open a second SQLite writer")
    schemas = {name: schema_for(name) for name in sorted(used_types)}
    reference_count = sum(validate_refs(schema) for schema in schemas.values())
    for name in response_types:
        leak = reachable_properties(schemas[name]) & excluded_fields
        if leak:
            raise ValueError("invalid_contract: public DTO contains excluded fields: " + name + ":" + repr(sorted(leak)))
    return {"status": "PASS", "phase": "registry", "scope": "local_registry_and_source_schema_only",
            "operations": len(operations), "management_operations": len(management),
            "referenced_types": sorted(used_types), "local_schema_references": reference_count,
            "response_types": sorted(response_types), "real_app_imported": False,
            "integrated_pass": False, "conditional_projection_rules_require_runtime": True}


def build_local_openapi(registry: JSONObject) -> JSONObject:
    """Derive a contract document; this is never evidence of a running app."""
    validate_registry(registry)
    # Management IPC DTOs are validated locally but never exported as HTTP
    # components. Collect only the types used by registered public operations.
    names: set[str] = set()
    error_types = obj(registry["common_errors"])
    for raw in cast(list[JSON], registry["operations"]):
        operation = obj(raw)
        names.add(cast(str, operation["response_type"]))
        if isinstance(operation["request_type"], str):
            names.add(cast(str, operation["request_type"]))
        if operation["path_parameters"]:
            names.add("ID")
        overrides = obj(operation.get("error_response_overrides", {}))
        for status in cast(list[int], operation["error_statuses"]):
            key = str(status)
            names.add(cast(str, overrides.get(key, error_types.get(key))))
        for parameter in cast(list[JSON], operation["query_parameters"]) + cast(list[JSON], operation.get("headers", [])):
            names.add(cast(str, obj(parameter)["type"]))

    def relocated(value: JSON, prefix: str) -> JSON:
        if isinstance(value, list):
            return [relocated(item, prefix) for item in value]
        if not isinstance(value, dict):
            return value
        result: JSONObject = {}
        for key, nested in value.items():
            if key == "$ref" and isinstance(nested, str):
                if not nested.startswith("#"):
                    raise ValueError("invalid_contract: nonlocal generated schema reference")
                result[key] = prefix + nested[1:]
            elif key == "mapping" and isinstance(nested, dict):
                result[key] = {tag: prefix + ref[1:] if isinstance(ref, str) and ref.startswith("#")
                               else relocated(ref, prefix) for tag, ref in nested.items()}
            else:
                result[key] = relocated(nested, prefix)
        return result

    schemas = {name: relocated(schema_for(name), "#/components/schemas/" + name.replace("~", "~0").replace("/", "~1"))
               for name in sorted(names)}
    paths: JSONObject = {}
    errors = obj(registry["common_errors"])
    for raw in cast(list[JSON], registry["operations"]):
        operation = obj(raw)
        parameters: list[JSON] = [{"name": name, "in": "path", "required": True,
                                   "schema": {"$ref": "#/components/schemas/ID"}}
                                  for name in cast(list[str], operation["path_parameters"])]
        for location, declarations in (("query", operation["query_parameters"]),
                                       ("header", operation.get("headers", []))):
            for declaration in cast(list[JSON], declarations):
                parameter = obj(declaration)
                shape: JSONObject = {"$ref": "#/components/schemas/" + cast(str, parameter["type"])}
                shape.update({key: parameter[key] for key in ("minimum", "maximum") if key in parameter})
                parameters.append({"name": parameter["name"], "in": location,
                                   "required": parameter["required"], "schema": shape})
        idem = operation["idempotency"]
        if idem is not None:
            parameters.append({"name": obj(idem)["header"], "in": "header", "required": True,
                               "schema": {"type": "string"}})
        responses: JSONObject = {
            str(operation["success_status"]): {"description": "Registered success response", "content": {
                cast(str, operation["content_type"]): {"schema": {
                    "$ref": "#/components/schemas/" + cast(str, operation["response_type"])}}}}}
        overrides = obj(operation.get("error_response_overrides", {}))
        for status in cast(list[int], operation["error_statuses"]):
            key = str(status)
            responses[key] = {"description": "Registered refusal/error response", "content": {
                "application/json": {"schema": {"$ref": "#/components/schemas/" +
                    cast(str, overrides.get(key, errors.get(key)))}}}}
        auth = obj(operation["auth"])
        item: JSONObject = {"operationId": operation["operation_id"], "parameters": parameters,
                            "responses": responses,
                            "x-openbi-owner": operation["owner"], "x-openbi-auth": dict(auth),
                            "x-openbi-privacy": operation["privacy"]}
        if operation["request_type"] is not None:
            item["requestBody"] = {"required": True, "content": {"application/json": {"schema": {
                "$ref": "#/components/schemas/" + cast(str, operation["request_type"])}}}}
        path = cast(str, operation["path"])
        if path not in paths:
            paths[path] = {}
        obj(paths[path])[cast(str, operation["method"]).lower()] = item
    document: JSONObject = {
        "openapi": "3.1.0", "info": {"title": "OpenBI contract-local HTTP bindings", "version": "1.0.0"},
        "x-openbi-contract-only": True, "x-openbi-operation-count": len(cast(list[JSON], registry["operations"])),
        # Authentication semantics are the registered x-openbi-auth extension;
        # cookie naming belongs to the session owner, not this contract exporter.
        "paths": paths, "components": {"schemas": schemas}}
    validate_refs(document)
    return document


def _expanded_shape(value: JSON, document: JSONObject, trail: tuple[str, ...] = ()) -> JSON:
    if isinstance(value, list):
        return [_expanded_shape(item, document, trail) for item in value]
    if not isinstance(value, dict):
        return value
    ref = value.get("$ref")
    if isinstance(ref, str):
        if ref in trail:
            raise ValueError("invalid_contract: cyclic schema reference in HTTP projection")
        target = obj(local_pointer(document, ref))
        value = {**target, **{k: v for k, v in value.items() if k != "$ref"}}
        trail = (*trail, ref)
    ignored = {"title", "description", "$defs", "$schema", "$id", "examples"}
    result = {key: _expanded_shape(nested, document, trail) for key, nested in value.items() if key not in ignored}
    discriminator = result.get("discriminator")
    if isinstance(discriminator, dict) and isinstance(discriminator.get("mapping"), dict):
        # Component relocation must not change the ABI comparison. Pydantic
        # emits local discriminator refs under $defs; an OpenAPI producer uses
        # components/schemas. Compare their resolved targets, retaining tags.
        mapping = cast(JSONObject, discriminator["mapping"])
        discriminator["mapping"] = {
            tag: _expanded_shape({"$ref": ref}, document, trail)
            if isinstance(ref, str) and ref.startswith("#/") else ref
            for tag, ref in mapping.items()
        }
    if isinstance(result.get("required"), list):
        result["required"] = sorted(cast(list[str], result["required"]))
    return result


def validate_app_openapi(document: JSONObject | None, registry: JSONObject) -> dict[str, object]:
    if document is None:
        return {"status": "PARTIAL", "phase": "integrated", "reason": "actual_app_openapi_not_supplied",
                "integrated_pass": False, "real_app_imported": False}
    validate_registry(registry)
    validate_refs(document)
    if not isinstance(document.get("openapi"), str) or not cast(str, document["openapi"]).startswith("3."):
        raise ValueError("invalid_contract: not an OpenAPI 3 document")
    paths = obj(document["paths"])
    actual_routes = {(method.upper(), path) for path, raw in paths.items() for method in obj(raw)
                     if method.lower() in ("get", "post", "put", "patch", "delete", "head", "options", "trace")}
    if actual_routes != EXPECTED_ROUTES:
        raise ValueError("invalid_contract: supplied app route surface differs from the frozen registry")
    for raw in cast(list[JSON], registry["operations"]):
        operation = obj(raw)
        path_item = obj(paths[cast(str, operation["path"])])
        actual = obj(path_item[cast(str, operation["method"]).lower()])
        params = [obj(_expanded_shape(p, document)) for p in
                  cast(list[JSON], path_item.get("parameters", [])) + cast(list[JSON], actual.get("parameters", []))]
        names = [cast(str, p["name"]) for p in params if p.get("in") == "path"]
        if set(names) != set(cast(list[str], operation["path_parameters"])) or len(names) != len(set(names)):
            raise ValueError("invalid_contract: actual path parameter surface differs")
        for parameter in params:
            if parameter.get("in") == "path":
                shape = _expanded_shape(parameter["schema"], document)
                if not parameter.get("required") or shape != _expanded_shape(schema_for("ID"), schema_for("ID")):
                    raise ValueError("invalid_contract: actual path ID schema differs")
        declared_queries = [obj(p) for p in cast(list[JSON], operation["query_parameters"])]
        query_params = [p for p in params if p.get("in") == "query"]
        if sorted(cast(str, p["name"]) for p in query_params) != sorted(cast(str, p["name"]) for p in declared_queries):
            raise ValueError("invalid_contract: actual query parameter surface differs")
        for declaration in declared_queries + [obj(p) for p in cast(list[JSON], operation.get("headers", []))]:
            location = "query" if declaration in declared_queries else "header"
            name = cast(str, declaration["name"])
            matching = [p for p in params if p.get("in") == location and
                        (cast(str, p["name"]).lower() == name.lower() if location == "header" else p["name"] == name)]
            if len(matching) != 1 or bool(matching[0].get("required", False)) != declaration["required"]:
                raise ValueError("invalid_contract: actual parameter requirement differs")
            expected_parameter = schema_for(cast(str, declaration["type"]))
            expected_parameter.update({k: declaration[k] for k in ("minimum", "maximum") if k in declaration})
            if _expanded_shape(matching[0]["schema"], document) != _expanded_shape(expected_parameter, expected_parameter):
                raise ValueError("invalid_contract: actual parameter schema differs")
        idempotency = operation["idempotency"]
        if idempotency is not None:
            name = cast(str, obj(idempotency)["header"])
            matching = [p for p in params if p.get("in") == "header" and cast(str, p["name"]).lower() == name.lower()]
            if len(matching) != 1 or matching[0].get("required") is not True:
                raise ValueError("invalid_contract: actual idempotency header is missing or optional")
            if obj(_expanded_shape(matching[0]["schema"], document)).get("type") != "string":
                raise ValueError("invalid_contract: actual idempotency header is not a string")
        expected_input = operation["request_type"]
        body = actual.get("requestBody")
        if expected_input is None:
            if body is not None:
                raise ValueError("invalid_contract: unexpected request body")
        else:
            body_obj = obj(body)
            media = obj(obj(body_obj["content"])["application/json"])
            expected_schema = schema_for(cast(str, expected_input))
            if body_obj.get("required") is not True or _expanded_shape(media["schema"], document) != _expanded_shape(expected_schema, expected_schema):
                raise ValueError("invalid_contract: actual input schema differs for " + cast(str, operation["operation_id"]))
        responses = obj(actual["responses"])
        success = str(operation["success_status"])
        approved_statuses = {success, *(str(status) for status in cast(list[int], operation["error_statuses"]))}
        if set(responses) != approved_statuses:
            raise ValueError("invalid_contract: actual response status surface differs")
        if success not in responses:
            raise ValueError("invalid_contract: success status missing")
        response = obj(responses[success])
        if set(obj(response["content"])) != {cast(str, operation["content_type"])}:
            raise ValueError("invalid_contract: actual success media surface differs")
        media = obj(obj(response["content"])[cast(str, operation["content_type"])])
        expected_schema = schema_for(cast(str, operation["response_type"]))
        if _expanded_shape(media["schema"], document) != _expanded_shape(expected_schema, expected_schema):
            raise ValueError("invalid_contract: actual output projection differs for " + cast(str, operation["operation_id"]))
        error_overrides = obj(operation.get("error_response_overrides", {}))
        error_types = obj(registry["common_errors"])
        for status in cast(list[int], operation["error_statuses"]):
            key = str(status)
            if key not in responses:
                raise ValueError("invalid_contract: error status missing for " + cast(str, operation["operation_id"]))
            expected_error = schema_for(cast(str, error_overrides.get(key, error_types.get(key))))
            if set(obj(obj(responses[key])["content"])) != {"application/json"}:
                raise ValueError("invalid_contract: actual error media surface differs")
            actual_error = obj(obj(obj(responses[key])["content"])["application/json"])["schema"]
            if _expanded_shape(actual_error, document) != _expanded_shape(expected_error, expected_error):
                raise ValueError("invalid_contract: actual error projection differs")
    return {"status": "PASS", "phase": "integrated", "scope": "provided_app_openapi_surface_only",
            "operations": len(cast(list[JSON], registry["operations"])), "real_app_imported": False, "integrated_pass": False,
            "runtime_http_projection_and_authorization_tested": False}


def check_registry() -> dict[str, object]:
    registry = cast(JSONObject, json.loads(REGISTRY_FILE.read_text(encoding="utf-8")))
    result = validate_registry(registry)
    result["registry_hash"] = "sha256:" + hashlib.sha256(REGISTRY_FILE.read_bytes()).hexdigest()
    return result


def check_local() -> dict[str, object]:
    """Verify the checked-in OpenAPI against the schemas and operation registry."""
    result = check_registry()
    registry = cast(JSONObject, json.loads(REGISTRY_FILE.read_text(encoding="utf-8")))
    expected = build_local_openapi(registry)
    actual = cast(JSONObject, json.loads(GENERATED_OPENAPI.read_text(encoding="utf-8")))
    if actual != expected:
        raise ValueError("invalid_contract: generated local OpenAPI differs from its source")
    result.update(generated_openapi="generated/http/openapi.contract.json",
                  generated_openapi_sha256=hashlib.sha256(GENERATED_OPENAPI.read_bytes()).hexdigest(),
                  generated_openapi_references=validate_refs(actual))
    return result


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--phase", choices=("registry", "integrated"), default="registry")
    parser.add_argument("--openapi")
    parser.add_argument("--report")
    args = parser.parse_args()
    try:
        registry = cast(JSONObject, json.loads(REGISTRY_FILE.read_text(encoding="utf-8")))
        if args.phase == "registry":
            result = check_local()
        else:
            document = None if args.openapi is None else cast(JSONObject, json.loads(Path(args.openapi).read_text(encoding="utf-8")))
            result = validate_app_openapi(document, registry)
    except (KeyError, TypeError, ValueError) as error:
        result = {"status": "FAIL", "phase": args.phase, "reason": str(error), "integrated_pass": False}
    if args.report:
        target = Path(args.report)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False))
    return {"PASS": 0, "FAIL": 1, "PARTIAL": 3}[cast(str, result["status"])]


if __name__ == "__main__":
    sys.exit(main())
