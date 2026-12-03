"""Export only the approved named observations used by the existing benchmark catalog."""
import argparse
import json
from pathlib import Path
import sys

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'src'))
from investment_challenger.orbis_members import ANNUAL, BAND_MEMBERS, related_industries
from investment_challenger.orbis_windows import company_window, prepare, read_source


def windows(data,catalog,cpi):
    prepared = prepare(data,catalog['industry_labels'])
    pieces = []
    for offset,years in [*((i,5) for i in range(6)),(0,4)]:
        frame,mask,expiry,*_ = company_window(data,prepared,cpi,offset,years)
        if years==4:
            related = 'Related: electrical and machinery equipment'
            prefixes = tuple(catalog['related_members'].get(related,['28']))
            mask &= expiry.eq(2025) & frame.industry.str.startswith(prefixes)
        pieces.append(frame.loc[mask].assign(offset=offset,years=years))
    return {key:frame for key,frame in pd.concat(pieces).groupby(['period','accounting_basis'])}


def verified_observations(groups,catalog):
    related = related_industries(catalog)
    for cohort in catalog['aggregates']:
        group = cohort['industry']
        records = groups[(cohort['period'],cohort['accounting_basis'])]
        prefixes = related.get(group)
        if prefixes is not None:
            selected = records.industry.str.startswith(tuple(prefixes))
        elif len(group)==2:
            selected = records.industry.str.startswith(group)
        else:
            selected = records.industry.eq(group)
        metric = 'real_growth' if cohort['price_basis']=='Real' else cohort['metric']
        bands = BAND_MEMBERS[cohort['revenue_group']]
        records = records.loc[selected & records.revenue_group.isin(bands) & np.isfinite(records[metric])]
        composition = {str(band):int(count) for band,count in records.revenue_group.value_counts().items() if count}
        cuts = cohort['percentiles']
        if (len(records)!=cohort['sample_size'] or records.index.has_duplicates or
                composition!=cohort['revenue_composition'] or
                not np.allclose(records[metric].quantile([int(p)/100 for p in cuts]),list(cuts.values()),
                                rtol=0,atol=1e-8)):
            raise ValueError(f'Cohort verification failed for {metric}, {group}, {cohort["period"]}.')
        yield records


def export(master,catalog,cpi,destination):
    data = read_source(master,include_company=True)
    visible = np.zeros((len(data),11),dtype=bool)
    for records in verified_observations(windows(data,catalog,cpi),catalog):
        for (offset,years),part in records.groupby(['offset','years']):
            visible[part.index,offset:offset+years+1] = True
    keep = visible.any(axis=1)
    result = data.loc[keep].drop(columns='supplement_bvd_id').copy()
    names = result.company.astype('string').str.strip()
    if names.isna().any() or names.eq('').any():
        raise ValueError('A verified peer is missing its company name.')
    # Sequential keys are generated for this export and carry no source identifiers.
    result['source_row'] = np.arange(1,len(result)+1)
    result['peer_record_key'] = 'peer-'+result['source_row'].astype(str)
    prefixes = tuple(field+'_y' for field,_ in ANNUAL)
    for column in result:
        if column.startswith(prefixes):
            offset = int(column.rsplit('_y',1)[1])
            result[column] = result[column].where(visible[keep,offset])
    destination.parent.mkdir(parents=True,exist_ok=True)
    result.to_csv(destination,index=False)
    released = read_source(destination,include_company=True)
    checked = sum(1 for _ in verified_observations(windows(released,catalog,cpi),catalog))
    print(f'Screened {len(data):,} source records. Exported {len(released):,} named peers. Verified {checked:,} catalog cohorts.')


if __name__=='__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('master',type=Path)
    parser.add_argument('destination',type=Path)
    args = parser.parse_args()
    catalog = json.loads((ROOT/'data/processed/orbis_peers.json').read_text())
    cpi = {int(year):index for year,index in json.loads((ROOT/'config/cpi.json').read_text())['index'].items()}
    export(args.master,catalog,cpi,args.destination)
