# Orbis benchmark quality audit

The original 65,096-record local master reproduced all 8,497 published distributions, including their sample sizes, revenue composition and all 99 published percentiles per distribution. The audit also reproduced the selected Hohenwald and Velbrück distributions and observations from the approved peer bundle. The catalog and bundled data were kept as published.

## Source and eligibility

- The export contains 60,898 unconsolidated records (U1/U2), 3,077 consolidated records (C1/C2) and 1,121 LF records. LF records do not qualify. No known consolidation code conflicted with an available supplement code. The screen also requires agreement with the supplement and Local GAAP throughout the window. It yielded 41,457 eligible unconsolidated and 7,292 consolidated five-year company-windows. A company can appear in separate periods. Cohorts always count companies within one period and one accounting basis.
- No duplicate BvD IDs or source-row keys were found. There were 22 missing identifiers and 22 missing latest closing dates. For 1,382 records with a readable latest close, its year differed from the export's reported latest year. The benchmark screen requires the dates to agree and the series to have consecutive, same-close, 12-month financials and positive annual revenue. The latest-window screen found 17,907 date-checked positive revenue histories, of which 11,510 had reported EBITDA in all six years. The screened catalog used zero package EBITDA recoveries.
- Amounts use the export's EUR-thousand convention, consistent with the extract's revenue selection and explicitly labelled companion EBITDA amounts. The master has no per-record currency or unit fields to validate independently. Ratios divide same-year amounts in the same units. Staff costs and materials have separate fields and metric-specific eligibility. This export lacks a comparable other-operating-expenses field. The audit excluded two negative staff-cost and 15 negative material-cost observations from those metrics across eligible five-year windows. Missing and nonfinite values are never filled with zero.
- Draft 2 starts with the reported two-digit division, original starting revenue band and matching five-year period. A configured related group can provide a reference. Wider bands, alternative accounting bases and prior periods are labelled indicative. Cohorts with fewer than 30 eligible observations publish no percentiles.

## Outlier sensitivity

The production pipeline retains finite unusual observations, including genuine losses. There were 2,635 distinct eligible companies with negative final EBITDA in at least one five-year window. An extreme alone cannot establish whether a record is erroneous. The table shows a diagnostic comparison using fences at three interquartile ranges below P25 and above P75. These exclusions were **only applied to this diagnostic**. Sample sizes and thresholds in the app use the original screened observations.

| Cohort | Published n | Outside fences | Published P10 / P25 / P50 / P75 / P90 | Diagnostic P10 / P25 / P50 / P75 / P90 |
| --- | ---: | ---: | --- | --- |
| Hohenwald nominal growth, 2019–2024, €10–50m | 60 | 1 | 0.22 / 3.10 / 5.72 / 9.39 / 15.38 | 0.39 / 3.29 / 5.99 / 9.55 / 15.50 |
| Hohenwald nominal growth, 2020–2025, €2–200m | 56 | 3 | −3.05 / 2.16 / 4.71 / 7.87 / 13.54 | −2.71 / 2.16 / 4.61 / 7.78 / 10.84 |
| Hohenwald EBITDA margin, 2019–2024, €10–50m | 58 | 3 | 1.87 / 4.40 / 7.75 / 10.57 / 15.01 | 2.15 / 4.54 / 7.76 / 10.54 / 13.73 |
| Hohenwald staff costs / revenue, 2019–2024, €10–50m | 58 | 0 | 7.15 / 11.94 / 18.79 / 39.81 / 52.03 | Same |
| Hohenwald materials costs / revenue, 2019–2024, €10–50m | 47 | 0 | 18.98 / 29.95 / 52.39 / 67.00 / 73.85 | Same |
| Velbrück EBITDA margin, 2020–2025, €10–50m | 54 | 1 | −1.60 / 4.49 / 8.46 / 12.78 / 23.71 | −1.60 / 4.21 / 8.35 / 12.73 / 23.02 |

Run this local audit with the project environment. It emits aggregate diagnostics only.

```sh
python scripts/audit_orbis_quality.py /path/to/local-orbis-master.csv \
  /path/to/case.xlsx --published-source data/published/orbis_named_peers.csv.gz
```
