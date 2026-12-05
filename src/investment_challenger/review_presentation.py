"""Compact status and benchmark views for the investor assessment."""
from html import escape

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from .assessment_validation import ATTENTION_LEVELS, peer_percentiles

SELLER_COLORS = {
    'Red':('#fce7e7','#8c2525'),'Amber':('#fff0d6','#81530a'),
    'Cannot check':('#eef0f3','#455364'),'Reference only':('#e4f0ff','#1e5298'),
    'No warning':('#ecf3f0','#334b48'),'Review':('#eee9f8','#554480'),
}
ATTENTION_COLORS = {
    'Normal':('#ecf3f0','#334b48'),'Attention':('#ffead6','#924309'),
    'High attention':('#eee3ff','#572885'),'Possible input error':('#fee4ea','#9d143c'),
}


def status_badge(status, *, attention=False):
    colors = ATTENTION_COLORS if attention else SELLER_COLORS
    bg,fg = colors.get(status,('#eef0f3','#455364'))
    st.markdown(f'<span style="display:inline-block;padding:2px 8px;border-radius:5px;background:{bg};color:{fg}">'
                f'{escape(status)}</span>',unsafe_allow_html=True)


def review_overview(rows):
    st.subheader('Investment review overview')
    labels = ('Red','Amber','Review','Investor inputs to review','Cannot check')
    counts = [sum(row['Tool finding']==label for row in rows) if label!='Investor inputs to review' else
              sum(row['Input attention'] not in ('Normal','—') for row in rows) for label in labels]
    cards = ''.join(f'<div><strong>{count}</strong><span>{escape(label)}</span></div>'
                    for label,count in zip(labels,counts))
    st.html(f'''
        <style>
            .ic-review-counts {{display:grid;grid-template-columns:repeat(auto-fit,minmax(104px,1fr));gap:8px;}}
            .ic-review-counts div {{display:flex;flex-direction:column;padding:10px 12px;
                border:1px solid rgba(120,130,140,.35);border-radius:8px;}}
            .ic-review-counts strong {{font-size:1.55rem;font-variant-numeric:tabular-nums;line-height:1.25;}}
            .ic-review-counts span {{font-size:.8rem;margin-top:3px;}}
        </style>
        <div class="ic-review-counts" aria-label="Investment review counts">{cards}</div>
    ''')
    def cell_style(value, colors):
        if value in colors:
            bg,fg = colors[value]
            return f'background-color:{bg};color:{fg};font-weight:600'
        return ''
    overview = (pd.DataFrame(rows).style
                .map(lambda value: cell_style(value,SELLER_COLORS),subset=['Tool finding'])
                .map(lambda value: cell_style(value,ATTENTION_COLORS),subset=['Input attention']))
    st.dataframe(overview,hide_index=True,width='stretch',key='investment-review-overview')


def attention_queue(items):
    ranked = sorted(items,key=lambda item:ATTENTION_LEVELS.index(item[1]),reverse=True)
    if ranked:
        with st.expander(f'Investor input attention · {len(ranked)}',expanded=True):
            for title,level in ranked:
                text,indicator = st.columns([3,1.2],gap='small')
                text.write(title)
                with indicator:
                    status_badge(level,attention=True)


def benchmark_scale(metric,unit,seller,history,peer,before,after):
    cuts = peer_percentiles(peer)
    fig = go.Figure()
    for label,bounds,color in (('Investor BEFORE',before,'#70819a'),('Investor AFTER',after,'#245d84')):
        if bounds is not None:
            fig.add_scatter(x=list(bounds),y=[label]*2,mode='lines+markers',
                            line=dict(width=7,color=color),hovertemplate=f'%{{x:,.2f}} {unit}<extra>{label}</extra>')
    for label,value,color,symbol in (('Seller',seller,'#9b5031','diamond'),('History',history,'#267469','circle')):
        if value is not None:
            fig.add_scatter(x=[value],y=[label],mode='markers',marker=dict(color=color,size=11,symbol=symbol),
                            hovertemplate=f'%{{x:,.2f}} {unit}<extra>{label}</extra>')
    if cuts:
        fig.add_scatter(x=list(cuts.values()),y=['Peers']*len(cuts),mode='markers',
                        marker=dict(color='#6b7280',size=9,symbol='line-ns-open'),
                        text=list(cuts),hovertemplate=f'%{{text}} · %{{x:,.2f}} {unit}<extra>Peers</extra>')
    if not fig.data:
        return
    fig.update_layout(height=90+26*len(fig.data),margin=dict(l=12,r=22,t=8,b=46),showlegend=False,
                      xaxis_title=unit,yaxis=dict(fixedrange=True,categoryorder='array',
                      categoryarray=['Peers','History','Seller','Investor AFTER','Investor BEFORE']))
    st.plotly_chart(fig,width='stretch',config={'displayModeBar':False},key=f'assessment-benchmark-{metric}')
    if cuts:
        band = 'Formal peer match' if peer.get('Accounting comparability')=='Formal' else 'Indicative peer reference'
        points = ' · '.join(f'{key} {value:,.2f}' for key,value in cuts.items())
        st.caption(f"{band} · n={peer['Valid peers']} · {peer.get('Benchmark period') or 'Period not recorded'} · {points}")
