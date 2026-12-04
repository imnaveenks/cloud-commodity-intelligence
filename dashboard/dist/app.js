'use strict';
const $ = id => document.getElementById(id);
const palette=['#007f82','#d78938','#4868aa','#a46189','#59a37a','#cf6258','#8a8f35','#7f74b4','#437985','#b3856d'];
let snapshot=null;
const finite=value=>typeof value==='number' && Number.isFinite(value);
const fmt=(n,d=1)=>finite(n)?n.toLocaleString('en-AU',{maximumFractionDigits:d,minimumFractionDigits:d}):'—';
const pct=n=>finite(n)?`${n>0?'+':''}${fmt(n)}%`:'—';
function validate(data){
 if(!data || !Array.isArray(data.rows) || !data.rows.length || data.rows.length>100000 || typeof data.run_id!=='string')throw new Error('Choose a valid private dashboard snapshot.');
 const seen=new Set();const histories=new Map();
 for(const r of data.rows){
  if(!/^\d{4}-\d{2}-\d{2}$/.test(r.observation_date)||!Number.isFinite(Date.parse(r.observation_date))||!r.observation_date.endsWith('-01')||new Date(r.observation_date).toISOString().slice(0,10)!==r.observation_date||!finite(r.price)||r.price<=0||!['Metals','Energy'].includes(r.category))throw new Error('Invalid price, month or category.');
  for(const name of ['commodity','series_id','unit','currency'])if(typeof r[name]!=='string'||r[name].length>150)throw new Error('Invalid commodity metadata.');
  for(const name of ['mom_pct','yoy_pct','volatility_12m_pct','moving_average_12m'])if(r[name]!==null&&!finite(r[name]))throw new Error('Invalid indicator.');
  const key=r.series_id+'|'+r.observation_date;if(seen.has(key))throw new Error('Snapshot contains duplicate monthly observations.');seen.add(key);
  if(r.run_id!==data.run_id)throw new Error('Snapshot contains mixed run identifiers.');
  if(!histories.has(r.series_id))histories.set(r.series_id,[]);histories.get(r.series_id).push(r.observation_date);
 }
 for(const dates of histories.values()){dates.sort();for(let i=1;i<dates.length;i++){const previous=new Date(dates[i-1]+'T00:00:00Z');previous.setUTCMonth(previous.getUTCMonth()+1);if(previous.toISOString().slice(0,10)!==dates[i])throw new Error('Snapshot contains gaps in monthly history.');}}
 return data;
}
function marketSummary(latest){
 const valid=latest.filter(r=>finite(r.mom_pct));
 return {valid:valid.length,positive:valid.filter(r=>r.mom_pct>0).length,
   average:valid.length?valid.reduce((sum,r)=>sum+r.mom_pct,0)/valid.length:null,
   leader:[...valid].sort((a,b)=>b.mom_pct-a.mom_pct)[0]||null,
   risk:[...latest].filter(r=>finite(r.volatility_12m_pct)).sort((a,b)=>b.volatility_12m_pct-a.volatility_12m_pct)[0]||null,
   aligned:new Set(latest.map(r=>r.observation_date)).size<=1};
}
function chartSeries(rows,range,focus){
 const groups=new Map();for(const r of rows){if(focus!=='all'&&r.series_id!==focus)continue;if(!groups.has(r.series_id))groups.set(r.series_id,[]);groups.get(r.series_id).push(r);}
 const ordered=[...groups].map(([id,rs])=>({id,rows:rs.sort((a,b)=>a.observation_date.localeCompare(b.observation_date))}));
 let dates=ordered.length?ordered[0].rows.map(r=>r.observation_date).filter(d=>ordered.every(s=>s.rows.some(r=>r.observation_date===d))):[];
 if(range!=='all')dates=dates.slice(-Number(range));
 return {dates,series:ordered.map(s=>{const rs=s.rows.filter(r=>dates.includes(r.observation_date));return {id:s.id,rows:rs.map(r=>({...r,value:100*r.price/rs[0].price}))};}).filter(s=>s.rows.length)};
}
function snapshotLabel(runId){
 const match=/^(\d{4})(\d{2})(\d{2})T(\d{2})(\d{2})(\d{2})\d{6}Z$/.exec(runId);
 if(!match)return 'Snapshot retrieval time unavailable';
 const date=new Date(`${match[1]}-${match[2]}-${match[3]}T${match[4]}:${match[5]}:${match[6]}Z`);
 if(!Number.isFinite(date.getTime()))return 'Snapshot retrieval time unavailable';
 return 'Snapshot retrieved '+date.toLocaleString('en-AU',{timeZone:'Australia/Perth',dateStyle:'medium',timeStyle:'short'})+' Perth time · Saved private snapshot';
}
function accept(data){snapshot=validate(data);$('download').disabled=false;$('status').textContent='Private snapshot loaded. Monthly benchmarks from IMF via FRED.';populateFocus();render();}
function universe(){return snapshot.rows.filter(r=>$('category').value==='all'||r.category===$('category').value);}
function populateFocus(){const selected=$('focus').value;const names=new Map(universe().map(r=>[r.series_id,r.commodity]));$('focus').replaceChildren(new Option('Compare all','all'),...[...names].map(([id,name])=>new Option(name,id)));if(names.has(selected))$('focus').value=selected;}
function latestRows(){const latest=new Map();for(const r of universe())if(!latest.has(r.series_id)||r.observation_date>latest.get(r.series_id).observation_date)latest.set(r.series_id,r);return [...latest.values()];}
function render(){if(!snapshot)return;let latest=latestRows();const mode=$('sort').value;latest.sort((a,b)=>mode==='commodity'?a.commodity.localeCompare(b.commodity):(b[mode]??-Infinity)-(a[mode]??-Infinity));
 const summary=marketSummary(latest);$('coverage').textContent=String(latest.length);$('positive').textContent=`${summary.positive} / ${summary.valid}`;
 $('snapshot-time').textContent=snapshotLabel(snapshot.run_id);
 const leader=summary.leader;$('leader').textContent=leader?pct(leader.mom_pct):'—';$('leader-note').textContent=leader?.commodity||'No observations';
 const end=latest.reduce((a,r)=>r.observation_date>a?r.observation_date:a,'');$('asof').textContent=end?new Date(end+'T00:00:00Z').toLocaleDateString('en-AU',{month:'short',year:'numeric',timeZone:'UTC'}):'—';
 const lag=end?Math.floor((Date.now()-Date.parse(end))/86400000):0;$('freshness').textContent=`Observation age: ${lag} days; monthly averages`;
 $('status').textContent=summary.aligned?'Private snapshot loaded. Monthly benchmarks from IMF via FRED.':'Warning: commodity observation months differ. Compare dates before drawing conclusions.';
 const breadth=summary.aligned?`${summary.positive} of ${summary.valid} benchmarks rose month over month; the equal-weighted monthly return was ${pct(summary.average)}.`:'Observation months differ, so a cross-market average is not shown.';
 const risk=summary.aligned&&summary.risk?` ${summary.risk.commodity} had the highest trailing 12-month variability (${fmt(summary.risk.volatility_12m_pct)} percentage points).`:'';
 $('briefing-text').textContent=breadth+risk+' Historical variability describes past price changes, not future direction.';
 $('lineage').textContent=`Snapshot: ${snapshot.run_id}`;
 const body=$('rows');body.replaceChildren();for(const r of latest){const row=document.createElement('tr');const name=document.createElement('td');const button=document.createElement('button');button.className='commodity-button';button.textContent=r.commodity;button.onclick=()=>{$('focus').value=r.series_id;draw();$('trends').scrollIntoView({behavior:'smooth'});};name.append(button);const note=document.createElement('small');note.textContent=`${r.category} · ${r.observation_date}`;name.append(note);row.append(name);
 for(const [value,small,change] of [[fmt(r.price,2),r.unit,false],[pct(r.mom_pct),'',true],[pct(r.yoy_pct),'',true],[fmt(r.moving_average_12m,2),r.unit,false],[finite(r.volatility_12m_pct)?fmt(r.volatility_12m_pct)+' pp':'—','',false]]){const cell=document.createElement('td');cell.textContent=value;if(change)cell.className=value.startsWith('+')?'up':value.startsWith('-')?'down':'';if(small){const s=document.createElement('small');s.textContent=small;cell.append(s);}row.append(cell);}body.append(row);}draw();}
function svgNode(tag,attrs={},content){const el=document.createElementNS('http://www.w3.org/2000/svg',tag);for(const [k,v]of Object.entries(attrs))el.setAttribute(k,v);if(content!==undefined)el.textContent=content;return el;}
function draw(){if(!snapshot)return;const focus=$('focus').value;const {dates,series}=chartSeries(universe(),$('range').value,focus);const values=series.flatMap(s=>s.rows.map(r=>r.value));const chart=$('chart');chart.replaceChildren();$('legend').replaceChildren();if(!values.length){chart.textContent='No observations match the selected filters.';return;}
 const width=Math.max(chart.clientWidth||1000,320),height=width<600?260:320,left=55,right=20,top=18,bottom=40;let lo=Math.min(...values),hi=Math.max(...values);const pad=Math.max((hi-lo)*.1,2);lo-=pad;hi+=pad;const x=d=>left+(dates.indexOf(d)/Math.max(dates.length-1,1))*(width-left-right);const y=v=>height-bottom-(v-lo)/(hi-lo)*(height-top-bottom);
 const svg=svgNode('svg',{viewBox:`0 0 ${width} ${height}`,role:'img','aria-label':'Commodity price comparison, rebased to 100 at the first visible month'});svg.append(svgNode('title',{},'Indexed monthly commodity prices'));
 for(let i=0;i<5;i++){const value=lo+(hi-lo)*i/4;svg.append(svgNode('line',{x1:left,x2:width-right,y1:y(value),y2:y(value),stroke:'#e5edf1'}),svgNode('text',{x:left-10,y:y(value)+4,'text-anchor':'end'},fmt(value,0)));}
 const indices=[...new Set([0,Math.floor((dates.length-1)/2),dates.length-1])];for(const i of indices)svg.append(svgNode('text',{x:x(dates[i]),y:height-12,'text-anchor':i===0?'start':i===dates.length-1?'end':'middle'},dates[i].slice(0,7)));
 series.forEach((s,i)=>{const color=palette[i%palette.length];svg.append(svgNode('path',{d:s.rows.map((r,j)=>`${j?'L':'M'}${x(r.observation_date).toFixed(2)},${y(r.value).toFixed(2)}`).join(' '),stroke:color,'stroke-width':2.3,fill:'none'}));for(const r of s.rows){const circle=svgNode('circle',{cx:x(r.observation_date),cy:y(r.value),r:4,fill:color,opacity:0,tabindex:focus==='all'?-1:0});circle.append(svgNode('title',{},`${r.commodity}, ${r.observation_date}: ${fmt(r.price,2)} ${r.unit}; index ${fmt(r.value)}`));circle.onfocus=()=>circle.setAttribute('opacity','1');circle.onblur=()=>circle.setAttribute('opacity','0');circle.onmouseenter=circle.onfocus;circle.onmouseleave=circle.onblur;svg.append(circle);}const item=document.createElement('span');const swatch=document.createElement('i');swatch.style.background=color;item.append(swatch,document.createTextNode(s.rows[0].commodity));$('legend').append(item);});chart.append(svg);}
function csvCell(v){const s=String(v??'');return '"'+(/^\s*[=+\-@]/.test(s)&&typeof v==='string'?"'":'')+s.replaceAll('"','""')+'"';}
$('download').onclick=()=>{if(!snapshot)return;const cols=['commodity','observation_date','price','unit','mom_pct','yoy_pct','moving_average_12m','volatility_12m_pct','run_id'];const csv=[cols,...latestRows().map(r=>cols.map(c=>r[c]))].map(row=>row.map(csvCell).join(',')).join('\r\n');const url=URL.createObjectURL(new Blob([csv],{type:'text/csv'}));const a=document.createElement('a');a.href=url;a.download='commodity-summary.csv';a.click();URL.revokeObjectURL(url);};
$('category').onchange=()=>{if(snapshot){populateFocus();render();}};$('range').onchange=draw;$('focus').onchange=()=>{if(snapshot)draw();};$('sort').onchange=render;
if(typeof window!=='undefined')window.addEventListener('resize',()=>{if(snapshot)draw();});
$('file').onchange=async e=>{try{const file=e.target.files[0];if(!file)return;if(file.size>30*1024*1024)throw new Error('Snapshot exceeds 30 MiB.');accept(JSON.parse(await file.text()));}catch(error){$('status').textContent=error.message;}};
fetch('data/dashboard.json',{cache:'no-store'}).then(r=>{if(!r.ok)throw new Error();return r.json();}).then(accept).catch(()=>{$('status').textContent='Load a private dashboard.json snapshot to explore the markets. No credentials or data leave this browser.';});
