"""Include the static UI and its runtime data in standard wheel builds."""
import os
from pathlib import Path

from hatchling.builders.hooks.plugin.interface import BuildHookInterface


class CustomBuildHook(BuildHookInterface):
    def initialize(self, version, build_data):
        if version == "editable":
            return
        root = Path(self.root)
        web = Path(os.environ.get("CONTRACTBI_WEB_DIST", root / "web/dist")).resolve()
        if not (web / "index.html").is_file() or not any((web / "assets").glob("*.js")):
            raise RuntimeError("Build the web assets with python scripts/build_wheel.py first.")
        resources = {
            str(web): "openbi/runtime/static",
            str(root / "contracts/schemas"): "openbi/assets/contracts/schemas",
            str(root / "contracts/auxiliary"): "openbi/assets/contracts/auxiliary",
            str(root / "contracts/contract-manifest.json"): "openbi/assets/contracts/contract-manifest.json",
            str(root / "samples/energy-demo"): "openbi/assets/samples/energy-demo",
            str(root / "samples/energy-showcase"): "openbi/assets/samples/energy-showcase",
            str(root / "samples/parcel-demo"): "openbi/assets/samples/parcel-demo",
        }
        for name in resources:
            path = Path(name)
            if path.is_symlink() or any(member.is_symlink() for member in path.rglob("*")):
                raise RuntimeError(f"Release resources cannot include symbolic links: {path.name}")
        build_data["force_include"].update(resources)
