"""Safe contract PublicSettings projection; no filesystem access or paid probe."""
from openbi.domain.contracts import ProviderConfig, PublicSettings

def public_settings(settings, auth_present=None, capabilities=None):
    present = auth_present or (lambda ref: False)
    available = capabilities or {}
    return PublicSettings(mode=settings.mode, query=settings.query, import_limits=settings.import_limits,
                          providers=[ProviderConfig(provider_id=p.provider_id, configured=True,
                                                    auth_present=bool(present(p.secret_ref)),
                                                    capabilities=list(available.get(p.provider_id, ())))
                                     for p in settings.model.providers])
