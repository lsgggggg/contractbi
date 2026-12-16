"""Compare browser cells with persisted, authorized query outputs."""
import json
import os
import sqlite3
import subprocess
from zipfile import ZipFile

import pytest

from openbi.config.settings import RuntimeSettings
from openbi.domain.contracts import ExecutionRecord, FactSet, QueryEvidence, RequestProposal, ResultEnvelope
from openbi.domain.hashing import bytes_hash
from openbi.runtime.lifecycle import write_private
from openbi.storage.repositories import envelope
from tests.e2e.test_workbench_browser import sanitize_trace
from tests.support.application.default_app import runtime_data
from tests.support.runtime.browser import ROOT, browser_app, catalogs, session_bridge, write


@pytest.mark.parametrize("limit,questions", [(1000, ("Q13", "Q12")), (2, ("Q13",))])
def test_visible_cells_and_authorized_results(tmp_path, limit, questions):
    oracle = json.loads((ROOT / "tests/fixtures/onboarding/oracle.json").read_text())["questions"]
    with runtime_data("browser-cells", tmp_path, timeout_ms=60_000) as runtime:
        settings = runtime.settings.to_mapping()
        settings["query"]["max_rows"] = limit
        runtime.settings = RuntimeSettings.from_mapping(settings)
        with browser_app(runtime) as app:
            session = session_bridge(runtime.path, app.url, "w_demo")
            private = runtime.path / "session.json"
            write_private(private, session)
            proposal = RequestProposal.model_validate(oracle["Q13"]["proposal"]).model_dump(mode="json")
            refusal = {**envelope("request_submission", "origin_control", "w_demo"),
                       "locale": "en", "mode": "structured", "output_mode": "both", "payload": {"proposal": proposal}}
            source = write(tmp_path / "input.json", {
                "base_url": app.url, "release": catalogs(runtime.path)["w_demo"],
                "questions": {q: oracle[q] for q in questions}, "refusal_body": refusal,
                "limit": limit, "query_timeout_ms": runtime.settings.query.timeout_ms,
                "ui_ready_timeout_ms": 120_000,
            })
            output = tmp_path / "browser.json"
            trace = tmp_path / "trace.zip"
            try:
                subprocess.run(["node", str(ROOT / "tests/support/execution/browser.mjs")], cwd=ROOT,
                               check=True, timeout=430, env=dict(os.environ,
                                   CONTRACTBI_EXECUTION_INPUT=str(source),
                                   CONTRACTBI_EXECUTION_SESSION=str(private),
                                   CONTRACTBI_EXECUTION_OUTPUT=str(output),
                                   CONTRACTBI_EXECUTION_SCREEN=str(tmp_path / "screen.png"),
                                   CONTRACTBI_EXECUTION_TRACE=str(trace)))
            finally:
                if trace.is_file():
                    secrets = [cookie["value"].encode() for cookie in session["cookies"]]
                    secrets += [value.encode() for value in session["headers"].values()]
                    sanitize_trace(trace, secrets, [runtime.path, ROOT])
                    with ZipFile(trace) as archive:
                        assert not any(secret in archive.read(member) for member in archive.namelist()
                                       for secret in secrets)
            report = json.loads(output.read_text())
            assert report["real_browser"] and report["route_response_replacements"] == 0
            assert report["request_origins"] == [app.url] and report["origin_refusal_status"] == 403
            database = (runtime.path / "state.sqlite3").as_uri() + "?mode=ro"
            objects = {}
            with sqlite3.connect(database, uri=True) as db:
                rows = db.execute("SELECT kind,storage_ref,file_hash FROM artifacts WHERE workspace_id=? AND available=1",
                                  ("w_demo",)).fetchall()
            for kind, ref, digest in rows:
                if kind not in ("execution_record", "result_envelope", "fact_set", "query_evidence"):
                    continue
                raw = (runtime.path / "artifacts" / ref).read_bytes()
                assert bytes_hash(raw) == digest
                value = json.loads(raw)
                objects.setdefault(kind, []).append(value.get("payload", value))
            for observed in report["queries"]:
                result = ResultEnvelope.model_validate(observed["result"])
                facts = FactSet.model_validate(observed["facts"])
                records = [ExecutionRecord.model_validate(value) for value in objects["execution_record"]
                           if value["execution_id"] == result.execution_id and value["state"] == "completed"]
                assert len(records) == 1 and records[0].result_id == result.object_id
                assert records[0].materialized_rows == len(result.rows)
                if limit == 2:
                    assert records[0].observed_rows == limit + 1
                    assert result.completeness.status == "truncated"
                evidence = next(QueryEvidence.model_validate(value) for value in objects["query_evidence"]
                                if value["query_id"] == result.query_id)
                assert evidence.redacted and evidence.sql_template is None
                assert result.model_dump(mode="json") in objects["result_envelope"]
                assert facts.model_dump(mode="json") in objects["fact_set"]
