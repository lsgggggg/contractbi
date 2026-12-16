"""runtime APIRouter for explicit application composition. Health never probes providers."""
from dataclasses import dataclass
from fastapi import APIRouter
from fastapi.responses import JSONResponse
from openbi.domain.contracts import HealthReport, HealthCheck

@dataclass
class HealthState:
    mode: str
    initialized: bool = False
    accepting: bool = False
    storage_available: bool = True
    model_configured: bool = False
    def report(self, *, live=False):
        ready=(live or (self.initialized and self.accepting and self.storage_available))
        checks=[HealthCheck(code='process',status='pass'),
                HealthCheck(code='state',status='pass' if self.initialized and self.storage_available else 'fail'),
                HealthCheck(code='model',status='pass' if self.model_configured else 'not_configured')]
        return HealthReport(status='ready' if ready else 'not_ready',mode=self.mode,checks=checks)

def metadata(privacy):
    return {'x-openbi-owner': 'runtime',
            'x-openbi-auth': {'mode': 'public_health', 'action': None, 'cookie': False,
                             'csrf': False, 'host_origin': False},
            'x-openbi-privacy': privacy}


def create_router(state: HealthState):
    router=APIRouter()
    @router.get('/health/live',response_model=HealthReport,operation_id='health_live',
                openapi_extra=metadata('No paid probe, paths, secrets or credential-bearing versions'))
    def live(): return state.report(live=True)
    @router.get('/health/ready',response_model=HealthReport,operation_id='health_ready',
                openapi_extra=metadata('Offline readiness allowed; no paid probe or secret/path details'),
                responses={503: {'model': HealthReport, 'description': 'Service is not ready'}})
    def ready():
        report=state.report()
        return JSONResponse(report.model_dump(mode='json'),status_code=200 if report.status=='ready' else 503)
    @router.get('/capabilities',response_model=HealthReport,operation_id='capabilities',
                openapi_extra=metadata('Health report exposes safe capability check codes only'))
    def capabilities(): return state.report()
    return router
