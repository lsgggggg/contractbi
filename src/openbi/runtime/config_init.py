"""Create an explicit local configuration without reading model credentials."""
from pathlib import Path
from urllib.parse import urlsplit

from openbi.config.settings import RuntimeSettings, SettingsError, default_mapping
from .lifecycle import write_private


def initialize_config(args):
    data_dir = Path(args.data_dir).expanduser().absolute()
    roots = [str(Path(root).expanduser().absolute()) for root in args.resource_root] or [str(data_dir)]
    settings = default_mapping(data_dir, roots)
    settings.update(mode=args.mode, port=args.port)
    if args.mode == 'live':
        url = args.base_url or ''
        try:
            parsed = urlsplit(url)
            port = parsed.port
        except ValueError:
            raise SettingsError() from None
        if (parsed.scheme != 'https' or not parsed.hostname or parsed.username is not None
                or parsed.password is not None or parsed.query or parsed.fragment
                or '?' in url or '#' in url or '\\' in url or any(c.isspace() for c in url)
                or port == 0 or parsed.path.rstrip('/').endswith('/chat/completions')
                or not args.model or args.model != args.model.strip()):
            raise SettingsError()
        settings['model']['providers'] = [{
            'provider_id': 'primary', 'base_url': url.rstrip('/'), 'model': args.model,
            'auth': 'bearer', 'secret_ref': args.secret_ref or 'primary',
        }]
    elif any((args.base_url, args.model, args.secret_ref)):
        raise SettingsError()
    validated = RuntimeSettings.from_mapping(settings)
    write_private(Path(args.output).expanduser().absolute(), validated.to_mapping(), replace=False)
    return {'mode': validated.mode}
