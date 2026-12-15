import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import vm from 'node:vm';

const source = readFileSync(new URL('./public/app.js', import.meta.url), 'utf8');
const axisCode = source.slice(source.indexOf('function assessmentAxis('), source.indexOf('\nfunction benchmarkCard('));
const node = (tag, attrs = {}, text = '') => ({tag, attrs, text, children: [],
  setAttribute(name, value) { this.attrs[name] = value; },
  append(...children) { this.children.push(...children); }});
const context = {document: {createElementNS: (_, tag) => node(tag)},
  el: (tag, attrs, ...children) => Object.assign(node(tag, attrs), {children}),
  format: value => String(value)};
vm.createContext(context);
vm.runInContext(axisCode, context);
const svgFor = options => context.assessmentAxis({key:'test',unit:'%',valid:true,...options}).children[0].children[0];
const classes = svg => svg.children.map(item => item.attrs.class);

test('historical ranges and supplementary cohorts do not imply warning thresholds', () => {
  const history = svgFor({referenceBand:{label:'History',values:[1,5]},revealed:true});
  assert.ok(classes(history).includes('range-history'));
  assert.ok(!classes(history).includes('zone-red'));
  const supplementary = svgFor({benchmark:{count:63,reference:true,percentiles:{10:1,25:2,50:3,75:4,90:5}}});
  assert.ok(classes(supplementary).includes('zone-reference'));
  assert.ok(!classes(supplementary).includes('zone-amber'));
});

test('historical, before and after ranges occupy distinct labelled rows', () => {
  const svg = svgFor({referenceBand:{label:'History',values:[180,200]},
    before:{minimum:250,maximum:252},after:{minimum:250,maximum:252},revealed:true});
  const lines = svg.children.filter(item=>['range-history','range-before','range-after'].includes(item.attrs.class));
  assert.deepEqual(lines.map(line=>line.attrs.y1),[164,193,222]);
  const labels = svg.children.filter(item=>['HISTORY','BEFORE','AFTER'].includes(item.textContent));
  assert.deepEqual(labels.map(item=>item.attrs.x),[185,185,185]);
  const values = svg.children.filter(item=>['180–200','250–252'].includes(item.textContent));
  assert.equal(values.length,3);
  assert.ok(values.every(item=>item.attrs.x === 185 && item.attrs['text-anchor'] === 'end'));
  assert.ok(lines.every(line=>line.attrs.x1 >= 220));
});

test('peer threshold colours require 30 observations and respect low-tail costs', () => {
  const percentiles = {10:1,25:2,50:3,75:4,90:5};
  const tooSmall = svgFor({benchmark:{count:29,percentiles}});
  assert.ok(!classes(tooSmall).includes('zone-red'));
  const costs = svgFor({benchmark:{count:30,metric:'staff',percentiles}});
  const zones = costs.children.filter(item => item.tag === 'rect').map(item=>item.attrs.class);
  assert.deepEqual(zones.slice(0,3),['zone-red','zone-amber','zone-normal']);
});

test('supporting peer charts are withheld before the first submission', () => {
  assert.match(source, /const contextCharts = \(isBefore \? \[\]/);
});

test('seller and historical marker lines start below their label lanes', () => {
  const svg = svgFor({seller:251.99,history:199.5,revealed:true});
  const markers = svg.children.filter(item=>['marker-forecast','marker-history'].includes(item.attrs.class));
  assert.equal(markers.length,2);
  assert.ok(markers.every(item=>item.attrs.y1 === 50));
  const labels = svg.children.filter(item=>['label-forecast','label-history'].includes(item.attrs.class));
  assert.ok(labels.every(item=>item.attrs.y < 50));
});
