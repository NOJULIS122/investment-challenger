"""Inline Orbis explorer backed by verified local cohort membership."""
import json
import os
import sqlite3
from pathlib import Path
import re

import streamlit as st

from .benchmarks import benchmark_severity, numerical_signal
from .config import MIN_PEERS
from .hosted_orbis import HOSTED_MASTER, runs_on_localhost
from .orbis_members import OrbisMembers
from .orbis_windows import MASTER
from .peer_groups import primary_peer_record
from .workbook_review import PEER_MEASURES
from .research_orbis import SOURCE, database_path, peer_details

from .universal_orbis import SOURCE as AGGREGATE_SOURCE

ROOT = Path(__file__).resolve().parents[2]

CATALOG = ROOT/'data/processed/orbis_peers.json'
PUBLISHED_MASTER = ROOT/'data/published/orbis_named_peers.csv.gz'
CPI = ROOT/'config/cpi.json'
LOOKUP_CODE = tuple(Path(__file__).with_name(name) for name in ('orbis_members.py','orbis_windows.py'))
RELATED_METRICS = {'growth': ('growth', 'real_growth'), 'margin': ('margin', 'margin_change'), 'staff': ('staff','materials')}


class CohortMismatch(ValueError):
    """Local source records do not reproduce the saved benchmark cohort."""


def selected_cohorts(review, metric=None):
    for peer in review.get('peers',[]):
        if ((peer.get('Valid peers') or 0) >= MIN_PEERS
                and (metric is None or peer['Key'] in RELATED_METRICS.get(metric,(metric,)))):
            yield peer


def percentile_position(value, cuts):
    if value is None:
        return ''
    previous = None
    for name in ('P10','P25','P50','P75','P90'):
        if (cutoff:=cuts.get(name)) is None:
            continue
        if value==cutoff:
            return f'At {name}'
        if value<cutoff:
            return f'{previous}–{name}' if previous else f'Below {name}'
        previous = name
    return f'Above {previous}' if previous else ''


def explorer_rows(review, metric=None):
    rows = []
    seller = {row['Assumption']:row.get('Seller plan') for row in review.get('metrics',[])}
    candidates = list(selected_cohorts(review,metric))
    primary = {key:primary_peer_record(peer for peer in candidates if peer['Key']==key)
               for key in dict.fromkeys(peer['Key'] for peer in candidates)}
    for peer in candidates:
        is_primary = peer is primary[peer['Key']]
        cuts = {
            p:float(v) for p,v in re.findall(r'(P\d+):\s*(-?\d+(?:\.\d+)?)',
                                             peer.get('Standard percentiles',''))
        }
        cuts.update(peer.get('Distribution') or {})
        _,unit,tail = PEER_MEASURES[peer['Key']]
        value = seller.get(peer['Assumption'])
        thresholds = review.get('thresholds',{})
        severity = benchmark_severity(value,peer,thresholds,tail)
        basis = 'Formal' if is_primary and peer.get('Accounting comparability')=='Formal' else 'Indicative'
        rows.append({
            'Metric key':peer['Key'],'Metric':peer['Assumption'],'NACE or related group':peer.get('Group'),
            'Industry':peer.get('Industry description'),
            'Starting revenue band':peer.get('Selected revenue bands') or peer.get('Size'),
            'Historical period':peer.get('Benchmark period') or peer.get('Period'),
            'Accounting basis':peer.get('Comparison basis'),
            'Price basis':'Real' if peer['Key']=='real_growth' else 'Nominal',
            'Role':'Primary' if is_primary else 'Sensitivity','Comparison':basis,'Severity':severity,
            'Warning':f'{basis} {severity}' if severity in ('Red','Amber') else severity,
            'Numerical signal':numerical_signal(value,peer,thresholds,tail,unit),
            'Percentile position':percentile_position(value,cuts),
            'Comparison reason':peer.get('Reason'),
            'Fallback level':peer.get('Fallback level'),
            'Level':peer.get('Level'),
            'Revenue composition':peer.get('Revenue composition'),
            'Source':peer.get('Source'),
            'Companies':peer['Valid peers'],
            **{p:cuts.get(p) for p in ('P25','P50','P75','P90','P10')},
        })
    return rows


def show_metric_peers(review, metric, *, label='View peers'):
    """Display only peer cohorts that contain a distribution."""
    cohorts = explorer_rows(review,metric)
    if not cohorts:
        if metric in ('growth','margin','staff','materials','productivity'):
            reason = next((peer.get('Reason') for peer in review.get('peers',[])
                           if peer['Key']==metric and peer.get('Reason')),None)
            if reason:
                st.caption(reason)
        return
    pairs = list(zip(cohorts,selected_cohorts(review,metric)))
    primary = [(row,peer) for row,peer in pairs if row['Role']=='Primary']
    alternatives = [(row,peer) for row,peer in pairs if row['Role']=='Sensitivity']
    if primary:
        focus = next((row for row,_ in primary if row['Metric key']==metric),primary[0][0])
        with st.expander(f"{label} ({focus['Companies']})"):
            show_peer_distribution(*zip(*primary))
    if alternatives:
        with st.expander('Supplementary peer companies'):
            show_peer_distribution(*zip(*alternatives))


@st.cache_resource(max_entries=1,show_spinner=False)
def local_members(master, catalog, cpi, versions):
    return OrbisMembers(master,catalog,cpi)


@st.cache_data(max_entries=32,show_spinner=False)
def member_table(master, catalog, cpi, versions, peer):
    details = local_members(master,catalog,cpi,versions).lookup(peer)
    if details is None:
        # Streamlit caches successful returns. A failed verification must be retryable.
        raise CohortMismatch
    return details


def peer_source(local):
    # A cloud proxy can bind Streamlit to loopback without a local master.
    sources = (HOSTED_MASTER,PUBLISHED_MASTER)
    if local:
        master = Path(os.environ.get('IC_ORBIS_MASTER',str(Path.home()/'Downloads'/MASTER))).expanduser()
        sources = (master,*sources)
    return next((source for source in sources if source.is_file()),None)


def show_peer_distribution(candidates, peers):
    if all(peer.get('Source') == AGGREGATE_SOURCE for peer in peers):
        st.caption('Aggregate catalog. This distribution provides peer counts and percentiles.')
        st.dataframe(candidates,hide_index=True,width='stretch')
        return
    local = runs_on_localhost()
    master = peer_source(local)
    research = database_path() if any(peer.get('Source')==SOURCE for peer in peers) else None
    if master is None and research is None:
        st.caption('The local Orbis master is unavailable. Set IC_ORBIS_MASTER to the original master CSV.'
                   if local else 'The benchmarks are available. An administrator can enable named peers by uploading the verified Orbis master.')
        st.dataframe(candidates,hide_index=True,width='stretch')
        return
    files = (master,CATALOG,CPI) if master is not None else (CATALOG,CPI)
    # The cache decorators track these wrappers, so include the imported lookup code too.
    try:
        versions = tuple((file.st_mtime_ns,file.st_size)
                         for file in (path.stat() for path in (*files,*LOOKUP_CODE)))
    except OSError:
        st.caption('Named peers unavailable from local Orbis. A lookup file could not be opened.')
        st.dataframe(candidates,hide_index=True,width='stretch')
        return
    labels = [f"{c['Metric']} · {c['Historical period']} · {c['Accounting basis']} · {c['Companies']} peers"
              for c in candidates]
    containers = st.tabs(labels) if len(labels)>1 else [st.container()]
    for container, label, candidate, peer in zip(containers,labels,candidates,peers):
        with container:
            st.caption((label+' · ' if len(labels)==1 else '') + f"{candidate['Price basis']} · "
                       f"{candidate['NACE or related group']} · €{candidate['Starting revenue band']} · "
                       f"{candidate['Fallback level']}")
            if candidate['Comparison']=='Indicative':
                st.caption(peer['Reason'])
            if candidate['Numerical signal']:
                st.write(f"**{candidate['Warning']}** · {candidate['Numerical signal']}")
            st.caption(f"{candidate['Role']} cohort · Comparability · {candidate['Comparison']}")
            cuts = [f'{p} {candidate[p]:.2f}' for p in ('P10','P25','P50','P75','P90') if candidate[p] is not None]
            st.caption(' · '.join(cuts))
            if peer.get('Source') == AGGREGATE_SOURCE:
                st.caption('Aggregate catalog. Peer counts and percentiles are shown above.')
                continue
            try:
                if peer.get('Source')==SOURCE:
                    if research is None:
                        st.caption('The local research database is unavailable.')
                        continue
                    details = peer_details(research,peer,json.loads(CATALOG.read_text()))
                    if details is None:
                        raise CohortMismatch
                    st.caption('Reconciled financial observations. Debtors, creditors and employee counts retain their source definitions.')
                    st.dataframe(details.drop(columns=['BvD ID']),hide_index=True,width='stretch',height=280)
                    continue
                details = member_table(*files,versions,peer)
            except CohortMismatch:
                st.caption('Named peers unavailable. The verified source does not match the saved cohort.')
                continue
            except (OSError,ValueError,TypeError,KeyError,sqlite3.Error) as error:
                st.caption(f'The app could not open this Orbis cohort ({type(error).__name__}).')
                continue
            st.caption('Each company is labelled with the closest of P25, P75 and P90 for this metric. '
                       'Ties show all matching labels. Sort by a column heading or use the search icon.')
            if not any(column.startswith('CAPEX ') for column in details):
                st.caption('CAPEX is unavailable in this source for the selected cohort.')
            year = candidate['Historical period'].split('–')[-1]
            leading = ['Company name','Closest to','Benchmark observation',f'Revenue (€k) {year}',
                       'Nominal revenue CAGR (%)',f'EBITDA (€k) {year}',f'EBITDA margin (%) {year}',
                       f'Staff costs (€k) {year}',f'CAPEX (€k) {year}']
            order = [column for column in leading if column in details]
            order.extend(column for column in details if column not in order)
            numbers = {column:st.column_config.NumberColumn(format='%.2f') for column in details
                       if details[column].dtype.kind in ('i','f')}
            st.dataframe(details,hide_index=True,width='stretch',height=280,
                         column_order=order,
                         column_config={**numbers,'Company name':st.column_config.TextColumn(pinned=True)})
