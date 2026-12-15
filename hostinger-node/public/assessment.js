const finite = value => typeof value === 'number' && Number.isFinite(value);

export function validBounds(key, minimum, maximum) {
  if (minimum === null && maximum === null) return true;
  if (!finite(minimum) || !finite(maximum) || minimum > maximum) return false;
  if (key === 'growth') return minimum > -100;
  if (['staff','productivity','capex','asking_price','downside'].includes(key)) return minimum >= 0;
  return true;
}

export function downsideExceptionRequired(result) {
  return !finite(result.moic) || !finite(result.irr) || !finite(result.values.target);
}

// Fixed absolute widths in the displayed units. No threshold is configured
// for euro-denominated amounts or multiples because case sizes vary widely.
export const wideRangeThresholds = Object.freeze({
  growth:25, margin:30, staff:40, productivity:null, capex:20,
  nwc:30, cash_flow:null, adjusted_ebitda:null, asking_price:null, downside:null
});
export function isWideRange(key, minimum, maximum) {
  const threshold = wideRangeThresholds[key];
  return finite(minimum) && finite(maximum) && finite(threshold) && maximum-minimum > threshold;
}
