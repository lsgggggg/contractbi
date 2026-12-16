"""Facts reference complete returned cells; they never recompute an aggregate."""
from openbi.domain.contracts import FactSet, Fact, Ok, Err
from openbi.domain.semantics import validate_domain
from openbi.storage.repositories import new_id, envelope
from openbi.storage.errors import info


class FactBuilder:
    def build_facts(self, result):
        try:
            validate_domain('ResultEnvelope', result.model_dump(mode='json'))
            indexes = {c.field_id: i for i, c in enumerate(result.columns)}
            scalar = len(result.columns) == 1 and result.row_count == 1
            facts = []
            for cell in result.cell_quality:
                col = result.columns[indexes[cell.field_id]]
                value = result.rows[cell.row_index][indexes[cell.field_id]]
                if cell.status != 'complete' or value is None:
                    continue
                if scalar and result.completeness.status in {'incomplete', 'truncated', 'coverage_unknown'}:
                    continue
                facts.append(Fact(fact_id=new_id('fact'), kind='scalar' if scalar else 'cell',
                    row_index=cell.row_index, field_id=cell.field_id, value=value, unit=col.unit))
            output = FactSet(**envelope('fact_set', new_id('facts'), result.workspace_id),
                result_id=result.object_id, completeness=result.completeness, facts=facts)
            validate_domain('FactSet', output.model_dump(mode='json'), {'ResultEnvelope': result.model_dump(mode='json')})
            return Ok(kind='ok', value=output)
        except (ValueError, KeyError, IndexError):
            return Err(kind='error', error=info('invalid_bindings'))
