"""Export the approved public subset of the local aggregate benchmark catalog."""

from collections import defaultdict
import gzip
import json

from investment_challenger.config import MIN_PEERS
from investment_challenger.peer_groups import ADJACENT_BANDS
from investment_challenger.universal_orbis import LOCAL_CATALOG, PUBLISHED_CATALOG, load_catalog

PARTITIONS = dict(ADJACENT_BANDS.values())
COHORT_FIELDS = {
    'industry', 'industry_description', 'revenue_group', 'period', 'reporting_year',
    'accounting_basis', 'eligible_companies', 'sample_size', 'usable_observations',
    'metric', 'definition', 'price_basis', 'units', 'source', 'data_quality',
    'cohort_status', 'band_reference', 'percentiles',
}
CATALOG_FIELDS = {
    'schema', 'minimum_companies', 'industry_labels', 'related_members', 'fallbacks',
    'unavailable_metrics', 'standard_percentiles', 'dense_cut_minimum',
}


def release(document):
    rows = [r for r in document['aggregates'] if r['sample_size'] >= MIN_PEERS]
    counts = defaultdict(dict)
    for row in rows:
        key = tuple(row[k] for k in ('metric', 'price_basis', 'period', 'accounting_basis'))
        counts[key][row['industry'], row['revenue_group']] = row['sample_size']
    approved = []
    for row in rows:
        key = tuple(row[k] for k in ('metric', 'price_basis', 'period', 'accounting_basis'))
        industry, band = row['industry'], row['revenue_group']
        # Protect small residual groups inferable by subtracting disclosed disjoint subgroups.
        children = [(industry, part) for part in PARTITIONS.get(band, ())]
        children += [(prefix, band) for prefix in document['related_members'].get(industry, ())
                     if len(prefix) == 2]
        remainder = row['sample_size'] - sum(counts[key].get(child, 0) for child in children)
        if children and 0 < remainder < MIN_PEERS:
            continue
        if band in PARTITIONS and any(
            0 < row['sample_size'] - counts[key][industry, narrower] < MIN_PEERS
            for narrower, parts in PARTITIONS.items()
            if set(parts) < set(PARTITIONS[band]) and (industry, narrower) in counts[key]
        ):
            continue
        approved.append({field: value for field, value in row.items() if field in COHORT_FIELDS})
    return {**{field: document[field] for field in CATALOG_FIELDS}, 'aggregates': approved,
            'publication_status': 'Aggregate release'}


if __name__ == '__main__':
    document = load_catalog(LOCAL_CATALOG)
    public = release(document)
    PUBLISHED_CATALOG.parent.mkdir(parents=True, exist_ok=True)
    with gzip.open(PUBLISHED_CATALOG, 'wt', encoding='utf-8') as stream:
        json.dump(public, stream, separators=(',', ':'), sort_keys=True, allow_nan=False)
    print(f'{len(public["aggregates"]):,} aggregate distributions released from {len(document["aggregates"]):,}.')
