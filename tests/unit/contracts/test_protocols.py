"""Three frozen G0 protocol cases; prefer the actual generated contract package."""
from __future__ import annotations

import argparse
import ast
from collections.abc import Callable
from copy import deepcopy
import importlib.util
import importlib
import inspect
import json
from pathlib import Path
import sys
from types import ModuleType
from typing import get_args, get_origin, get_type_hints
import unittest

from pydantic import TypeAdapter, ValidationError

PRODUCT = Path(__file__).resolve().parents[3]
sys.dont_write_bytecode = True
sys.path.insert(0, str(PRODUCT))
sys.path.insert(0, str(PRODUCT / "tools/contracts"))
from contracts.models import common as c, roots as r, auxiliary as a
import check_openapi

GENERATED_PRESENT = (PRODUCT / "src/openbi/domain/contracts/__init__.py").is_file()
if GENERATED_PRESENT:
    sys.path.insert(0, str(PRODUCT / "src"))
    # Once generated contracts exist, all ABI checks and DTO validation below
    # use the real generated package, not a source-only test bridge.
    generated_contracts = importlib.import_module("openbi.domain.contracts")
    c = r = a = generated_contracts

PROTOCOL_FILE = PRODUCT / "src/openbi/domain/protocols.py"
CORE = {
    "AccessResolver": ("resolve_access", a.ServiceResult, r.AccessContext),
    "QueryAuthorizer": ("authorize_query", a.ServiceResult, a.AuthorizedScope),
    "CatalogPublisher": ("publish_catalog", a.ServiceResult, a.PublishReceipt),
    "Planner": ("plan", a.PlanResult, a.PlanningOutput),
    "Compiler": ("compile", a.ServiceResult, a.CompilationOutput),
    "QueryExecutor": ("execute", a.ServiceResult, a.ExecutionOutput),
    "FactBuilder": ("build_facts", a.ServiceResult, r.FactSet),
    "Presenter": ("present", a.ServiceResult, r.DashboardDocument),
    "VersionCommitter": ("commit_version", a.ServiceResult, a.CommitReceipt),
    "AnswerCommitter": ("commit_answer", a.ServiceResult, a.CommitReceipt),
    "RunPublisher": ("publish_run", a.ServiceResult, a.CommitReceipt),
}
MANAGEMENT = {
    ("InstallationAdministration", "create_workspace"): a.WorkspaceReceipt,
    ("InstallationAdministration", "create_session"): a.SafeSessionReceipt,
    ("ResourceAdministration", "register_resource"): a.PublicResource,
    ("ImportAdministration", "import_data"): a.ImportReceipt,
    ("CatalogAdministration", "inspect_catalog"): a.CatalogInspectReceipt,
    ("CatalogAdministration", "confirm_catalog"): a.CatalogConfirmationReceipt,
    ("CatalogAdministration", "publish_catalog_request"): a.PublishReceipt,
    ("PolicyAdministration", "publish_policy"): a.PolicyReceipt,
}


def source_protocols() -> ModuleType:
    """Load the real generated ABI; before generation, use source DTOs explicitly.

    The temporary package is private to this check. It never installs a fake
    openbi.domain.contracts module or masks the later generated package.
    """
    if GENERATED_PRESENT:
        return importlib.import_module("openbi.domain.protocols")
    name = "_contract_protocol_source_check"
    package = ModuleType(name)
    package.__path__ = []
    dto = ModuleType(name + ".contracts")
    for source in (c, r, a):
        for identifier in vars(source):
            if not identifier.startswith("_"):
                setattr(dto, identifier, getattr(source, identifier))
    sys.modules[name] = package
    sys.modules[dto.__name__] = dto
    spec = importlib.util.spec_from_file_location(name + ".protocols", PROTOCOL_FILE)
    if spec is None or spec.loader is None:
        raise AssertionError("protocol source loader missing")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def must_reject(operation: Callable[[], object]) -> None:
    try:
        operation()
    except (ValidationError, ValueError):
        return
    raise AssertionError("invalid input was accepted")


def error_value() -> dict[str, object]:
    return {"code": "access_denied", "retryable": False, "message_key": "access_denied", "safe_context": {}}


def check_return_union() -> dict[str, object]:
    protocols = source_protocols()
    for protocol_name, (method_name, alias, payload) in CORE.items():
        method = getattr(getattr(protocols, protocol_name), method_name)
        hint = get_type_hints(method)["return"]
        assert get_origin(hint) is alias and get_args(hint) == (payload,), (protocol_name, hint)
    for (protocol_name, method_name), payload in MANAGEMENT.items():
        hint = get_type_hints(getattr(getattr(protocols, protocol_name), method_name))["return"]
        assert get_origin(hint) is a.ServiceResult and get_args(hint) == (payload,), (protocol_name, hint)
    service = TypeAdapter(a.ServiceResult[a.CommitReceipt])
    plan = TypeAdapter(a.PlanResult[a.CommitReceipt])
    receipt = {"job_id": "job1", "version_id": None, "run_binding_id": None, "committed_seq": 1}
    ok = {"kind": "ok", "value": receipt}
    err = {"kind": "error", "error": error_value()}
    assert isinstance(service.validate_python(ok), a.Ok)
    assert isinstance(service.validate_python(err), a.Err)
    clarified = {
        "kind": "clarification",
        "value": {"schema_version": "openbi/clarification_set/v1", "object_id": "clarify1", "workspace_id": "w_demo",
                  "provenance": {"origin": "synthetic", "producer": "manual", "parents": []},
                  "request_id": "req1", "catalog_release_id": "cat1", "auth_version": 1,
                  "expires_at": "2026-10-01T00:00:00Z", "answered": [],
                  "questions": [{"question_id": "q1", "slot": "display", "message_key": "choose_display",
                                 "options": [{"option_id": "o1", "label": "Table", "value": "table"}]}]},
    }
    variants = [ok, err, clarified, {"kind": "unsupported", "error": error_value()}, {"kind": "denied", "error": error_value()}]
    assert [plan.validate_python(value).kind for value in variants] == ["ok", "error", "clarification", "unsupported", "denied"]
    invalid = [
        {"kind": "fallback", "value": receipt},
        {"kind": "error", "error": error_value(), "value": receipt},
        {"kind": "ok", "value": None},
        {"kind": "ok", "value": receipt, "error": error_value()},
        {"kind": "unsupported", "error": error_value(), "value": receipt},
        {"kind": "denied", "error": {**error_value(), "raw_exception": "not_allowed"}},
    ]
    for value in invalid:
        must_reject(lambda value=value: plan.validate_python(value))
    must_reject(lambda: service.validate_python(clarified))
    publish = inspect.signature(protocols.CatalogPublisher.publish_catalog)
    assert list(publish.parameters) == ["self", "draft", "approval", "context", "base_catalog_release_id"]
    assert publish.parameters["base_catalog_release_id"].default is inspect.Parameter.empty
    present = get_type_hints(protocols.Presenter.present)
    assert present["spec"] is a.PresentationSpec
    assert get_type_hints(protocols.QueryExecutor.execute)["cancellation"] is protocols.CancellationToken
    class Token:
        def is_cancelled(self) -> bool:
            return False
    assert isinstance(Token(), protocols.CancellationToken)
    assert not Token().is_cancelled()
    return {"core_signatures": 11, "management_signatures": 8, "service_branches": 2, "plan_branches": 5, "negative_union_cases": 7,
            "catalog_base_cas_required": True, "explicit_presentation_spec": True,
            "cancellation_read_only": True,
            "binding_mode": "actual_generated_package" if GENERATED_PRESENT else "actual_source_DTOs_private_test_namespace"}


def check_no_untyped_payload() -> dict[str, object]:
    tree = ast.parse(PROTOCOL_FILE.read_text(encoding="utf-8"))
    imports = [node for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)]
    assert any(node.level == 1 and node.module == "contracts" for node in imports)
    assert not any(node.module and any(word in node.module for word in ("fastapi", "duckdb", "sqlglot", "provider", "api.")) for node in imports)
    assert not any(isinstance(node, ast.Name) and node.id in {"Any", "object", "dict"} for node in ast.walk(tree))
    method_count = 0
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            method_count += 1
            assert node.returns is not None
            assert node.args.vararg is None and node.args.kwarg is None
            for parameter in [*node.args.posonlyargs, *node.args.args, *node.args.kwonlyargs]:
                if parameter.arg != "self":
                    assert parameter.annotation is not None
            for annotation in [node.returns, *[p.annotation for p in node.args.args if p.annotation]]:
                assert not any(isinstance(part, ast.Name) and part.id == "list" for part in ast.walk(annotation)
                               if isinstance(annotation, ast.Name))
    assert method_count == 20
    local_http = check_openapi.check_registry()
    assert local_http["operations"] == 24 and local_http["management_operations"] == 8
    assert local_http["integrated_pass"] is False
    assert not check_openapi.validate_app_openapi(None, check_openapi.obj(
        json.loads(check_openapi.REGISTRY_FILE.read_text())))["integrated_pass"]
    # Genuine mutations of the registered surface / local schema references.
    registry = json.loads(check_openapi.REGISTRY_FILE.read_text())
    changed = deepcopy(registry); changed["operations"].pop()
    must_reject(lambda: check_openapi.validate_registry(changed))
    changed = deepcopy(registry); changed["operations"][0]["response_type"] = "ExecutionBundle"
    must_reject(lambda: check_openapi.validate_registry(changed))
    changed = deepcopy(registry); changed["operations"][5]["path_parameters"] = ["workspace_id"]
    must_reject(lambda: check_openapi.validate_registry(changed))
    changed = deepcopy(registry); changed["operations"][10]["auth"]["csrf"] = False
    must_reject(lambda: check_openapi.validate_registry(changed))
    changed = deepcopy(registry); changed["management_operations"][0]["request_type"] = "UnregisteredDTO"
    must_reject(lambda: check_openapi.validate_registry(changed))
    must_reject(lambda: check_openapi.validate_refs({"$ref": "#/components/schemas/missing"}))
    must_reject(lambda: check_openapi.validate_refs({"$ref": "https://invalid.example/schema.json"}))
    return {"typed_methods": method_count, "untyped_payloads": 0, "implementation_imports": 0,
            "http_registry": local_http, "negative_registry_checks": 7,
            "actual_app_verdict_without_app": "PARTIAL"}


def check_settings_boundary() -> dict[str, object]:
    query = {"timeout_ms": 10000, "max_rows": 1000, "max_bytes": 2097152, "threads": 1,
             "memory_mib": 128, "temp_mib": 256, "concurrency": 1, "queue_capacity": 1}
    limits = {"bytes": 1048576, "rows": 1000, "columns": 32}
    provider = {"provider_id": "provider1", "base_url": "https://example.invalid/api", "model": "model1",
                "auth": "bearer", "secret_ref": "credential1"}
    runtime = {"mode": "offline", "host": "127.0.0.1", "port": 8080, "data_dir": "/synthetic/data",
               "allowed_resource_roots": ["/synthetic/imports"], "query": query, "import_limits": limits,
               "model": {"max_attempts": 2, "max_output_tokens": 256, "timeout_seconds": 30, "providers": [provider]}}
    build = {"toolchain_file": "/synthetic/toolchain.json", "tool_root": "/synthetic/tools",
             "run_dir": "/synthetic/runs", "evidence_dir": "/synthetic/evidence", "node_heap_mib": 1024, "test_workers": 1}
    public = {"mode": "offline", "query": query, "import_limits": limits,
              "providers": [{"provider_id": "provider1", "configured": False, "auth_present": False, "capabilities": []}]}
    assert a.RuntimeSettings.model_validate(runtime).data_dir == "/synthetic/data"
    assert a.BuildSettings.model_validate(build).test_workers == 1
    assert a.PublicSettings.model_validate(public).model_dump() == public
    must_reject(lambda: a.PublicSettings.model_validate(runtime))
    must_reject(lambda: a.PublicSettings.model_validate(build))
    for field in ("data_dir", "secret_ref", "tool_root", "api_key"):
        must_reject(lambda field=field: a.PublicSettings.model_validate({**public, field: "not_public"}))
    bad_provider = {**public, "providers": [{**public["providers"][0], "secret_ref": "credential1"}]}
    must_reject(lambda: a.PublicSettings.model_validate(bad_provider))
    must_reject(lambda: a.ProviderSetting.model_validate({**provider, "secret_ref": "raw/key/value"}))
    must_reject(lambda: a.ProviderSetting.model_validate({**provider, "provider_id": "../escape"}))
    must_reject(lambda: a.ProviderSetting.model_validate({**provider, "api_key": "not_a_field"}))
    must_reject(lambda: TypeAdapter(c.ID).validate_python("Uppercase"))
    must_reject(lambda: TypeAdapter(c.ID).validate_python("invalid/id"))
    must_reject(lambda: a.RuntimeSettings.model_validate({**runtime, "query": {**query, "max_rows": True}}))
    return {"runtime_and_build_internal": True, "public_projection_only": True, "secret_ref_is_ID": True,
            "negative_settings_checks": 13, "runtime_R003_live_config_equivalence": "DEFERRED_NOT_TESTED",
            "filesystem_and_effective_secret_permissions": "DEFERRED_NOT_TESTED"}


def run_cases() -> list[dict[str, object]]:
    checks = {
        "contract.PROTOCOL.return_union": check_return_union,
        "contract.PROTOCOL.no_untyped_payload": check_no_untyped_payload,
        "contract.PROTOCOL.settings_boundary": check_settings_boundary,
    }
    cases: list[dict[str, object]] = []
    for case_id, check in checks.items():
        try:
            details = check()
            status = "PASS"
        except Exception as error:
            details = {"error_type": type(error).__name__, "reason": str(error)}
            status = "FAIL"
        cases.append({"case_id": case_id, "owner": "contracts", "phase": "g0", "status": status, "details": details})
    return cases


class ProtocolCases(unittest.TestCase):
    def test_return_union(self) -> None:
        check_return_union()

    def test_no_untyped_payload(self) -> None:
        check_no_untyped_payload()

    def test_settings_boundary(self) -> None:
        check_settings_boundary()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--report")
    args = parser.parse_args()
    cases = run_cases()
    if args.report:
        target = Path(args.report)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(cases, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"planned": 3, "passed": sum(case["status"] == "PASS" for case in cases), "cases": cases}, ensure_ascii=False))
    return 0 if all(case["status"] == "PASS" for case in cases) else 1


if __name__ == "__main__":
    sys.exit(main())
