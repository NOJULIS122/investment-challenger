"""Read the opt-in aggregate catalog without access to any company accounts."""

from functools import lru_cache
import gzip
import json
import os
from pathlib import Path

SOURCE = 'Orbis reconciled aggregate catalog'
SCHEMA = 'investment-challenger-orbis-aggregates-v1'
ROOT = Path(__file__).resolve().parents[2]
PUBLISHED_CATALOG = ROOT / 'data/published/orbis_benchmarks.json.gz'
LOCAL_CATALOG = ROOT / 'outputs/orbis_catalog/orbis_benchmarks.json.gz'


def configured_catalog():
    path = os.environ.get('IC_ORBIS_BENCHMARK_CATALOG')
    return Path(path).expanduser() if path else None


@lru_cache(maxsize=3)
def _load(path, modified, size):
    opener = gzip.open if path.suffix == '.gz' else open
    with opener(path, 'rt', encoding='utf-8') as stream:
        return json.load(stream)


def load_catalog(path):
    path = Path(path)
    stat = path.stat()
    return _load(path, stat.st_mtime_ns, stat.st_size)
