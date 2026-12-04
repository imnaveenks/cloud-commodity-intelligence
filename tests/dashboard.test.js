'use strict';
const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const {test}=require('node:test');
const elements=new Map();let downloaded=null;let clicked=false;
const context={console,Blob,document:{getElementById:id=>{if(!elements.has(id))elements.set(id,{});return elements.get(id);},createElement:()=>({click:()=>{clicked=true;}})},
 URL:{createObjectURL:blob=>{downloaded=blob;return 'blob:test';},revokeObjectURL:()=>{}},
 fetch:()=>Promise.reject(new Error('No network in tests'))};
vm.createContext(context);
vm.runInContext(fs.readFileSync('dashboard/dist/app.js','utf8')+'\nthis.api={validate,csvCell,marketSummary,chartSeries,snapshotLabel};',context);
const row={observation_date:'2020-01-01',price:10,category:'Metals',commodity:'Copper',series_id:'COPPER',
 unit:'USD/metric ton',currency:'USD',run_id:'snapshot',mom_pct:null,yoy_pct:null,volatility_12m_pct:null,moving_average_12m:null};
const snapshot={run_id:'snapshot',rows:[row]};
test('valid snapshot preserves undefined early-history indicators',()=>assert.equal(context.api.validate(snapshot),snapshot));
test('duplicates and mixed lineage are rejected',()=>{
 assert.throws(()=>context.api.validate({...snapshot,rows:[row,row]}),/duplicate/);
 assert.throws(()=>context.api.validate({...snapshot,rows:[{...row,run_id:'other'}]}),/mixed/);
});
test('invalid dates and discontinuous monthly history are rejected',()=>{
 assert.throws(()=>context.api.validate({...snapshot,rows:[{...row,observation_date:'2020-02-31'}]}),/Invalid/);
 assert.throws(()=>context.api.validate({...snapshot,rows:[row,{...row,observation_date:'2020-03-01'}]}),/gaps/);
});
test('CSV strings are formula-safe while numeric signs and quotes survive',()=>{
 assert.equal(context.api.csvCell(' =1+1'),'"\' =1+1"');
 assert.equal(context.api.csvCell(-12),'"-12"');
 assert.equal(context.api.csvCell('a,"b"'),'"a,""b"""');
});
test('market breadth excludes missing returns and uses equal weights',()=>{
 const summary=context.api.marketSummary([{...row,mom_pct:10,volatility_12m_pct:3},{...row,commodity:'Oil',mom_pct:-4,volatility_12m_pct:9},{...row,mom_pct:null}]);
 assert.equal(summary.valid,2);assert.equal(summary.positive,1);assert.equal(summary.average,3);assert.equal(summary.risk.commodity,'Oil');
 assert.equal(context.api.marketSummary([row,{...row,observation_date:'2020-02-01'}]).aligned,false);
});
test('comparison uses a common baseline and selected lookback',()=>{
 const data=[row,{...row,observation_date:'2020-02-01',price:20},{...row,series_id:'OIL',commodity:'Oil',observation_date:'2020-02-01',price:100}];
 const all=context.api.chartSeries(data,'all','all');assert.equal(all.dates[0],'2020-02-01');assert.equal(all.series.length,2);
 for(const series of all.series)assert.equal(series.rows[0].value,100);
 const focus=context.api.chartSeries(data,'all','COPPER');assert.equal(focus.dates.length,2);assert.equal(focus.series[0].rows[1].value,200);
 assert.equal(context.api.chartSeries(data,'1','COPPER').dates.length,1);
});
test('retrieval timestamp is separate from the observation month',()=>{
 assert.match(context.api.snapshotLabel('20261204T073642831173Z'),/4 Dec 2026/);
 assert.match(context.api.snapshotLabel('snapshot'),/unavailable/);
 assert.match(context.api.snapshotLabel('20261304T073642831173Z'),/unavailable/);
});
test('actual export handler exports filtered values, units and run lineage',async()=>{
 vm.runInContext('snapshot='+JSON.stringify({run_id:'snapshot',rows:[row,{...row,commodity:'Gas',series_id:'GAS',category:'Energy',unit:'USD/MMBtu',mom_pct:-2.5}]})+';',context);
 elements.get('category').value='Energy';elements.get('download').onclick();
 assert.equal(clicked,true);const csv=await downloaded.text();
 assert.match(csv,/"Gas"/);assert.match(csv,/"USD\/MMBtu"/);assert.match(csv,/"-2.5"/);assert.match(csv,/"snapshot"/);assert.doesNotMatch(csv,/"Copper"/);
 assert.equal(csv.split('\r\n').length,2);
});
