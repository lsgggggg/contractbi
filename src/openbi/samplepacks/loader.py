"""Declarative packs; third-party manifests cannot choose executable code."""
from pathlib import Path
from openbi.domain.hashing import pack_content_hash, validated_files
from openbi.connections.errors import require
from openbi.connections.resources import ResourceFiles
from openbi.onboarding.manifest import parse_manifest


def load_pack(manifest_bytes: bytes, manifest_directory: Path, resources: ResourceFiles):
    manifest = parse_manifest(manifest_bytes)
    require(manifest.profile == 'tiny', 'profile unsupported', 'unsupported_profile')
    require(manifest.provenance.generator_id in (None, 'builtin_energy_tiny'), 'untrusted generator', 'import_rejected')
    files = []
    for item in manifest.files:
        validated_files([(item.relative_path, b'')])
        content, _ = resources.read(manifest_directory / item.relative_path)
        files.append((item.relative_path, content))
    for relative in [*manifest.scenario_refs, manifest.provenance.attribution_ref]:
        validated_files([(relative, b'')])
        # No script is run. These declared metadata files must also remain in
        # the registered local pack root, even if not part of the data digest.
        resources.read(manifest_directory / relative)
    return manifest, tuple(files), pack_content_hash(manifest.model_dump(mode='json'), files)
