"""Trusted synthetic generator. The tiny recipe has no random branch."""
from __future__ import annotations
import csv
from datetime import date, timedelta
import io
from pathlib import Path
from openbi.domain.hashing import bytes_hash
from openbi.connections.errors import require

SEED = 20261001
REFERENCE_CLOCK = '2026-10-01T00:00:00+08:00'


def canonical_files(profile: str = 'tiny', seed: int = SEED,
                    reference_clock: str = REFERENCE_CLOCK) -> tuple[tuple[str, bytes], ...]:
    require(profile == 'tiny', 'supported profile', 'unsupported_profile')
    require(type(seed) is int and seed == SEED and reference_clock == REFERENCE_CLOCK,
            'fixed recipe seed/clock', 'unsupported_profile')
    def csv_bytes(header, rows):
        buffer = io.StringIO(newline='')
        writer = csv.writer(buffer, lineterminator='\n')
        writer.writerow(header); writer.writerows(rows)
        return buffer.getvalue().encode('utf-8')
    stations = csv_bytes(('station_code', 'station_label', 'unit'),
                         [('A', '甲站', 'kWh'), ('B', '乙站', 'kWh'), ('C', '丙站', 'kWh')])
    rows = []
    for s, station in enumerate(('A', 'B', 'C'), 1):
        for d in range(1, 5):
            used = '' if (s, d) == (3, 3) else '0.00' if (s, d) == (1, 2) else f'{10*s+d}.00'
            rows.append((station, (date(2026, 9, 27) + timedelta(days=d-1)).isoformat(), used, f'{100*s+5*d}.00'))
    return (('data-spec/station_day.csv', csv_bytes(('station_code', 'record_day', 'used_kwh', 'meter_kwh'), rows)),
            ('data-spec/stations.csv', stations))


def generate(directory: Path, profile: str = 'tiny', seed: int = SEED,
             reference_clock: str = REFERENCE_CLOCK) -> dict[str, str | int]:
    require(directory.is_absolute() and directory.is_dir() and directory.resolve() == directory,
            'generator destination', 'unsafe_data_dir')
    files = canonical_files(profile, seed, reference_clock)
    for relative, _ in files:
        target = directory / relative
        require(not target.exists(), 'generator never overwrites', 'import_rejected')
        require(not target.parent.is_symlink(), 'generator path link', 'unsafe_data_dir')
    for relative, content in files:
        target = directory / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open('xb') as stream: stream.write(content)
    return {'seed': seed, 'reference_clock': reference_clock, 'stations_rows': 3,
            'station_day_rows': 12, 'rows': 15,
            **{relative: bytes_hash(content) for relative, content in files}}
