"""Serve only the packaged local web snapshot, after registered API routes."""
from importlib.resources import files
from pathlib import Path
from fastapi.staticfiles import StaticFiles
from starlette.responses import Response
from .errors import RuntimeFailure

class LocalStaticFiles(StaticFiles):
    async def get_response(self,path,scope):
        if path.startswith('api/v1/demo/'):
            return Response(status_code=404)
        response=await super().get_response(path,scope)
        response.headers['Content-Security-Policy']="default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; connect-src 'self'; img-src 'self' data:; font-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'"
        response.headers['X-Content-Type-Options']='nosniff'
        return response

def mount_static(app, root=None):
    if root is None:
        root = Path(str(files('openbi.runtime').joinpath('static')))
        web = Path(__file__).resolve().parents[3] / 'web'
        if not root.exists() and (web / 'package.json').is_file():
            root = web / 'dist'
    else:
        root = Path(root)
    if root.is_symlink():raise RuntimeFailure('unsafe_data_dir',2)
    # Source checkouts can run the API before building the UI.
    if not root.exists():return False
    if not (root/'index.html').is_file():raise RuntimeFailure('missing_prerequisite',2)
    app.mount('/',LocalStaticFiles(directory=root,html=True,follow_symlink=False),name='openbi-static')
    return True
