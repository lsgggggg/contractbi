#!/usr/bin/env python3
"""Build the production web bundle and its Python wheel."""
import argparse
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

if __package__:
    from .generate_licenses import ROOT, generate
else:
    from generate_licenses import ROOT, generate


def build(output, prebuilt_web=None):
    output.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ)
    env.setdefault("SOURCE_DATE_EPOCH", "1735689600")
    with TemporaryDirectory(prefix="contractbi-build-") as directory:
        static = prebuilt_web or Path(directory) / "web"
        if prebuilt_web is None:
            install = ["pnpm", "--dir", "web", "install", "--frozen-lockfile"]
            if store := os.environ.get("PNPM_STORE_PATH"):
                install += ["--store-dir", store]
            subprocess.run(install, cwd=ROOT, check=True)
            subprocess.run(["pnpm", "--dir", "web", "exec", "vite", "build",
                            "--outDir", str(static)], cwd=ROOT, check=True)
            generate(ROOT / "THIRD_PARTY_LICENSES.md")
        env["CONTRACTBI_WEB_DIST"] = str(static.resolve())
        subprocess.run([sys.executable, "-m", "build", "--wheel", "--no-isolation",
                        "--outdir", str(output), str(ROOT)], check=True, env=env)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out-dir", type=Path, default=ROOT / "dist")
    parser.add_argument("--web-dist", type=Path, help="Reuse a built web bundle and existing license inventory.")
    args = parser.parse_args()
    build(args.out_dir.resolve(), args.web_dist)
