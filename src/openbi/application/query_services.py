"""Job-scoped real query components; storage and resource adapters stay with owners."""
from pathlib import Path
from openbi.planning.validate import QueryRepository
from openbi.planning.planner import Planner
from openbi.compiler.duckdb import Compiler
from openbi.execution.runner import QueryExecutor
from openbi.execution.worker import connect
from openbi.facts.build import FactBuilder
from openbi.storage.errors import StateError
from .service import QueryServices


class RealQueryServices:
    def __init__(self, database, authorizer, settings, resources, resource_files,
                 run_dir: Path, record_sink, *, driver_factory=connect):
        self.database, self.authorizer, self.settings = database, authorizer, settings
        self.resources, self.resource_files = resources, resource_files
        self.run_dir, self.record_sink = Path(run_dir), record_sink
        self.driver_factory = driver_factory

    def __call__(self, context, job_id: str, request_id: str) -> QueryServices:
        planner = Planner(QueryRepository(self.database, self.authorizer), request_id, self.settings.query)
        compiler = Compiler(planner, self.settings.query)

        def executor(identifier):
            if identifier != job_id:
                raise StateError('invalid_bindings')
            return QueryExecutor(compiler, self.resources, self.resource_files, self.run_dir, job_id,
                lambda record: self.record_sink(context, job_id, record), driver_factory=self.driver_factory)

        return QueryServices(planner, compiler, executor, FactBuilder())
