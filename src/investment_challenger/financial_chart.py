"""Interactive charts of the uploaded financial workbook."""
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

MONEY_FIELDS = {
    'Revenue':'Revenue','EBITDA':'EBITDA','EBIT':'EBIT','CAPEX':'CAPEX',
    'Staff costs':'Staff costs','Material costs':'Material costs','Other costs':'Other operating costs',
    'Inventory':'Inventory','Trade receivables':'Trade receivables','Trade payables':'Trade payables',
    'Change in trade NWC':'Change in trade working capital','Seller simple FCF':'Seller simple FCF',
    'Seller FCFF':'Seller FCFF','Seller cash taxes':'Seller cash taxes','D&A':'Depreciation and amortisation',
    'Depreciation':'Depreciation','Change in operating NWC':'Change in operating working capital',
}
HISTORICAL_LINES = {
    'Balance sheet':('Total assets','Equity','Cash and cash equivalents'),
    'Cash flow':('Cash flow from operating activities','Cash flow from investing activities',
                 'Cash flow from financing activities','Free cash flow (CFO + CFI)'),
}


def chart_financials(case):
    actuals = case.actuals.assign(Period='Actual')
    forecasts = case.plan.assign(Period='Seller plan')
    data = pd.concat([actuals,forecasts]).rename_axis('Year').reset_index()
    result = data[['Year','Period']].copy()
    for field,label in MONEY_FIELDS.items():
        if field in data:
            result[f'{label} (€m)'] = data[field]/1000
    revenue = data['Revenue'].where(data['Revenue']>0)
    result['EBITDA margin (%)'] = data['EBITDA'].div(revenue)*100
    if 'Employees' in data:
        result['Employees'] = data['Employees']
    if 'Tax rate' in data:
        result['Seller tax rate (%)'] = data['Tax rate']*100
    for sheet,lines in HISTORICAL_LINES.items():
        for label in lines:
            values = [case.source.number(sheet,label,i) for i in range(len(actuals))]
            actual_values = pd.Series(values,dtype=float,index=actuals.index)/1000
            result[f'{label} (€m)'] = result['Year'].map(actual_values)
    return result.dropna(axis='columns',how='all')


def financial_figure(data,x,y):
    figure = go.Figure()
    for period,color,dash in (('Actual','#126B73','solid'),('Seller plan','#606EAE','dash')):
        series = data.loc[data['Period']==period].sort_values('Year')
        if x!='Year':
            series = series.dropna(subset=[x,y])
        if not series[y].notna().any():
            continue
        figure.add_scatter(
            x=series[x],y=series[y],customdata=series['Year'],
            name=period,mode='lines+markers' if x=='Year' else 'markers',
            connectgaps=False,marker={'color':color,'size':8},
            line={'color':color,'dash':dash,'width':2.5},
            hovertemplate=(f'<b>%{{customdata}}</b><br>{y} %{{y:,.2f}}' +
                           (f'<br>{x} %{{x:,.2f}}' if x!='Year' else '') +
                           '<extra>%{fullData.name}</extra>'),
        )
    figure.update_layout(
        xaxis_title=x,yaxis_title=y,height=345,margin={'l':0,'r':16,'t':10,'b':5},
        legend={'orientation':'h','yanchor':'bottom','y':1,'x':0},
    )
    if x=='Year':
        figure.update_xaxes(dtick=1,tickformat='d')
    return figure


@st.fragment
def show_financial_chart(case, digest):
    st.markdown('**Financial chart**')
    data = chart_financials(case)
    measures = [column for column in data if column not in ('Year','Period')]
    if not measures:
        st.caption('The workbook contains no numeric financial series to chart.')
        return
    x_axis,y_axis = st.columns(2)
    x = x_axis.selectbox('X-axis',['Year',*measures],key=f'chart-x-{digest}')
    y_choices = [measure for measure in measures if measure!=x]
    if not y_choices:
        st.caption('Choose Year on the X-axis to plot this measure.')
        return
    default = y_choices.index('Revenue (€m)') if 'Revenue (€m)' in y_choices else 0
    y = y_axis.selectbox('Y-axis',y_choices,index=default,key=f'chart-y-{digest}')
    chart = financial_figure(data,x,y)
    if not chart.data:
        st.caption('These measures have no overlapping data in the workbook.')
        return
    st.plotly_chart(chart,width='stretch',key=f'financial-chart-{digest}')
