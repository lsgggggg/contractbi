"""Count committed records rather than inferring execution from a log line."""
from sqlalchemy import select,func
from openbi.storage import models as m

def counts(database):
    with database.transaction(write=False) as c:
        return {table.name:c.execute(select(func.count()).select_from(table)).scalar_one()
                for table in (m.artifacts,m.document_versions,m.jobs,m.job_events,m.query_recipes)}

def execution_count(database):
    with database.transaction(write=False) as c:
        return c.execute(select(func.count()).select_from(m.artifacts).where(
                          m.artifacts.c.kind=='execution_record')).scalar_one()
