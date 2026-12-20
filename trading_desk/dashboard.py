"""Professional read-only trading-desk dashboard (V2.1).

Single HTML page, inline CSS/JS/canvas only — no CDN, works fully
offline on the user's i3/8GB Windows laptop and on iPad. The page
renders from an embedded initial state, then auto-refreshes via
``GET /api/state`` every 15s without a full reload. ``/api/health``
stays available for smoke checks.

Alert-only: there are NO order controls anywhere on this page.
Data-source labels (spot mirror / SYNTHETIC / MT5) are shown exactly
as the runtime reports them; nothing here claims profitability.
"""

from __future__ import annotations

import dataclasses
import json
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

AGENT_NAMES = [
    "Technical Analyst", "Liquidity Analyst", "Order Flow Analyst",
    "Quantitative Analyst", "Risk Management Analyst",
    "Macro Research Analyst", "Strategy Supervisor",
]

_CSS = """
:root{--bg:#0b0e13;--panel:#131824;--panel2:#171e2e;--line:#232c42;
--text:#e8ecf4;--muted:#8b96ad;--green:#22c55e;--red:#ef4444;
--amber:#f59e0b;--blue:#3b82f6;--cyan:#22d3ee;--gold:#eab308}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--text);
font-family:system-ui,-apple-system,'Segoe UI',Roboto,sans-serif}
.wrap{max-width:1440px;margin:0 auto;padding:16px}
header.top{display:flex;flex-wrap:wrap;gap:12px;align-items:center;
justify-content:space-between;padding:14px 18px;background:linear-gradient(
135deg,#131a2c,#0e1422);border:1px solid var(--line);border-radius:16px}
h1{font-size:22px;margin:0}h1 .sub{display:block;font-size:13px;
color:var(--muted);font-weight:500;margin-top:3px}
.banner{background:#5b1616;border:1px solid #8a2323;color:#fecaca;
padding:9px 14px;border-radius:10px;font-weight:700;font-size:13px;
letter-spacing:.03em;margin:12px 0}
.banner.snap{background:#4a3503;border-color:#92600a;color:#fde68a}
.pill{display:inline-flex;align-items:center;gap:6px;padding:5px 11px;
border:1px solid var(--line);border-radius:999px;font-size:12.5px;
background:var(--panel2);white-space:nowrap}
.dot{width:9px;height:9px;border-radius:50%;background:var(--muted)}
.dot.ok{background:var(--green);box-shadow:0 0 8px var(--green)}
.dot.err{background:var(--red);box-shadow:0 0 8px var(--red)}
.dot.warn{background:var(--amber);box-shadow:0 0 8px var(--amber)}
.headmeta{display:flex;gap:8px;flex-wrap:wrap;align-items:center}
.kpis{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));
gap:12px;margin:12px 0}
.kpi{background:var(--panel);border:1px solid var(--line);
border-radius:14px;padding:14px}
.kpi .v{font-size:26px;font-weight:800}.kpi .l{color:var(--muted);
font-size:12.5px;margin-top:2px}
.grid2{display:grid;grid-template-columns:1fr 1fr;gap:14px}
@media(max-width:900px){.grid2{grid-template-columns:1fr}}
.card{background:var(--panel);border:1px solid var(--line);
border-radius:16px;padding:16px;margin-bottom:14px;overflow:hidden}
.card h2{margin:0 0 4px;font-size:17px}
.card h3{margin:14px 0 6px;font-size:14px;color:var(--cyan)}
.muted{color:var(--muted);font-size:13px;line-height:1.55}
.price{font-size:32px;font-weight:800;letter-spacing:.01em}
.up{color:var(--green)}.down{color:var(--red)}
.src{font-size:12px;color:var(--amber);line-height:1.5;word-break:break-word}
.stats{display:grid;grid-template-columns:repeat(auto-fit,minmax(105px,1fr));
gap:8px;margin-top:10px}
.stat{background:var(--panel2);border:1px solid var(--line);
border-radius:10px;padding:8px 10px}
.stat .v{font-weight:700;font-size:15px}.stat .l{color:var(--muted);
font-size:11.5px}
canvas.chart{width:100%;height:220px;display:block;margin-top:10px;
background:#0d1220;border:1px solid var(--line);border-radius:10px}
canvas.small{height:150px}
table{border-collapse:collapse;width:100%;font-size:13px}
th,td{border-bottom:1px solid var(--line);padding:7px 8px;text-align:left;
vertical-align:top}th{color:var(--muted);font-weight:600;font-size:12px;
text-transform:uppercase;letter-spacing:.04em}
.tblwrap{overflow-x:auto}
.badge{display:inline-block;padding:2px 9px;border-radius:999px;
font-size:11.5px;font-weight:800}
.l1{background:#334155;color:#cbd5e1}.l2{background:#854d0e;color:#fde68a}
.l3{background:#14532d;color:#86efac}
.buy{color:var(--green);font-weight:800}.sell{color:var(--red);
font-weight:800}
details summary{cursor:pointer;color:var(--cyan);font-size:12.5px}
details ul{margin:6px 0;padding-left:18px;color:var(--muted);
font-size:12.5px;line-height:1.6}
.agents{display:grid;grid-template-columns:repeat(auto-fit,minmax(230px,1fr));
gap:12px}
.agent{background:var(--panel2);border:1px solid var(--line);
border-radius:14px;padding:13px}
.agent .nm{font-weight:800;font-size:14.5px}
.stance{font-size:11px;font-weight:800;padding:2px 8px;border-radius:999px}
.st-SUPPORTS{background:#14532d;color:#86efac}
.st-CAUTION{background:#7f1d1d;color:#fca5a5}
.st-NEUTRAL{background:#334155;color:#cbd5e1}
.st-UNAVAILABLE{background:#4a3503;color:#fde68a}
.st-WAITING{background:#1e293b;color:#94a3b8}
.confbar{height:6px;background:#0d1220;border-radius:99px;margin:8px 0;
overflow:hidden}.confbar i{display:block;height:100%;background:var(--cyan)}
.chips{display:flex;gap:8px;flex-wrap:wrap}
.chip{padding:6px 12px;border-radius:999px;border:1px solid var(--line);
background:var(--panel2);font-size:12.5px}
.bar-row{display:grid;grid-template-columns:170px 1fr 70px;gap:10px;
align-items:center;font-size:13px;margin:6px 0}
.bar{height:12px;background:#0d1220;border-radius:99px;overflow:hidden}
.bar i{display:block;height:100%}
footer{color:var(--muted);font-size:12.5px;line-height:1.7;padding:6px 4px 24px}
"""

_JS = r"""
const SNAPSHOT = window.__SNAPSHOT__ === true;
let STATE = window.__INITIAL_STATE__ || {};
const $ = id => document.getElementById(id);
const esc = v => String(v ?? '').replace(/[&<>"']/g,
  c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const fmt = (v,d=2) => (v===null||v===undefined||v===''||isNaN(v))
  ? '—' : Number(v).toLocaleString('en-IN',
      {minimumFractionDigits:d,maximumFractionDigits:d});
const ist = ts => { if(!ts) return '—'; const d=new Date(ts);
  return isNaN(d)?esc(ts):d.toLocaleString('en-IN',
    {timeZone:'Asia/Kolkata',day:'2-digit',month:'short',
     hour:'2-digit',minute:'2-digit',hour12:true})+' IST'; };
function clock(){ $('clock').textContent = new Date().toLocaleString(
  'en-IN',{timeZone:'Asia/Kolkata',weekday:'short',day:'2-digit',
  month:'short',hour:'2-digit',minute:'2-digit',second:'2-digit',
  hour12:true}) + ' IST'; }
setInterval(clock,1000); clock();

function botInfo(sym){
  const bots = STATE.bots || {};
  const b = bots[sym] || {};
  const health = b.health || STATE.feed_health?.[sym] ||
    (sym==='BTCUSDT'?STATE.btc:STATE.gold) || {};
  return {...b, health,
    source: b.source || health.source || 'not started',
    status: health.status || b.status || '—',
    candles: b.candles || [],
    signals_emitted: b.signals_emitted ?? health.signals ?? 0,
    polls: b.polls ?? '—'};
}
function statusDot(st,src){
  if(/ERROR|FAIL/i.test(st||'')) return 'err';
  if(/SYNTHETIC|DEMO/i.test((src||'')+(st||''))) return 'warn';
  if(/OK/i.test(st||'')) return 'ok';
  return '';
}
function drawCandles(cv, candles, accent){
  if(!cv) return;
  const dpr = window.devicePixelRatio||1;
  const W = cv.clientWidth, H = cv.clientHeight;
  cv.width=W*dpr; cv.height=H*dpr;
  const x=cv.getContext('2d'); x.scale(dpr,dpr);
  x.fillStyle='#0d1220'; x.fillRect(0,0,W,H);
  if(!candles || candles.length<2){
    x.fillStyle='#8b96ad'; x.font='13px system-ui';
    x.fillText('Chart data abhi nahi hai — bot poll ke baad aayega',14,H/2);
    return; }
  const pad={l:8,r:64,t:12,b:20};
  let hi=-1e18, lo=1e18;
  candles.forEach(c=>{hi=Math.max(hi,c.high);lo=Math.min(lo,c.low);});
  const span=(hi-lo)||1; hi+=span*.06; lo-=span*.06;
  const Y=v=>pad.t+(hi-v)/(hi-lo)*(H-pad.t-pad.b);
  x.strokeStyle='#1c2740'; x.fillStyle='#8b96ad'; x.font='11px system-ui';
  for(let i=0;i<=4;i++){ const v=lo+(hi-lo)*i/4, y=Y(v);
    x.beginPath(); x.moveTo(pad.l,y); x.lineTo(W-pad.r,y); x.stroke();
    x.fillText(fmt(v, v>1000?0:1), W-pad.r+6, y+4); }
  const cw=(W-pad.l-pad.r)/candles.length;
  candles.forEach((c,i)=>{
    const cx=pad.l+cw*i+cw/2, up=c.close>=c.open;
    x.strokeStyle=up?'#22c55e':'#ef4444'; x.fillStyle=x.strokeStyle;
    x.beginPath(); x.moveTo(cx,Y(c.high)); x.lineTo(cx,Y(c.low)); x.stroke();
    const t=Y(Math.max(c.open,c.close)), b=Y(Math.min(c.open,c.close));
    x.fillRect(cx-Math.max(1,cw*.32), t, Math.max(2,cw*.64),
               Math.max(1.5,b-t)); });
  const last=candles[candles.length-1].close;
  x.strokeStyle=accent; x.setLineDash([5,4]);
  x.beginPath(); x.moveTo(pad.l,Y(last)); x.lineTo(W-pad.r,Y(last));
  x.stroke(); x.setLineDash([]);
  x.fillStyle=accent; x.font='bold 11px system-ui';
  x.fillText(fmt(last,last>1000?0:2), W-pad.r+6, Y(last)+4);
}
function drawEquity(cv, curve){
  if(!cv) return;
  const dpr=window.devicePixelRatio||1, W=cv.clientWidth, H=cv.clientHeight;
  cv.width=W*dpr; cv.height=H*dpr;
  const x=cv.getContext('2d'); x.scale(dpr,dpr);
  x.fillStyle='#0d1220'; x.fillRect(0,0,W,H);
  x.fillStyle='#8b96ad'; x.font='12px system-ui';
  if(!curve || !curve.length){
    x.fillText('Paper equity curve: abhi koi closed paper trade nahi hai',
               14,H/2); return; }
  const vals=[0,...curve.map(p=>p.cum_r)];
  let hi=Math.max(...vals), lo=Math.min(...vals);
  if(hi===lo){hi+=1;lo-=1;}
  const pad={l:10,r:52,t:12,b:18};
  const X=i=>pad.l+i/(vals.length-1||1)*(W-pad.l-pad.r);
  const Y=v=>pad.t+(hi-v)/(hi-lo)*(H-pad.t-pad.b);
  x.strokeStyle='#334155'; x.setLineDash([4,4]);
  x.beginPath(); x.moveTo(pad.l,Y(0)); x.lineTo(W-pad.r,Y(0)); x.stroke();
  x.setLineDash([]);
  x.strokeStyle='#22d3ee'; x.lineWidth=2; x.beginPath();
  vals.forEach((v,i)=> i?x.lineTo(X(i),Y(v)):x.moveTo(X(i),Y(v)));
  x.stroke(); x.lineWidth=1;
  x.fillStyle='#22d3ee';
  x.fillText(fmt(vals[vals.length-1])+'R', W-pad.r+6, Y(vals[vals.length-1])+4);
}
function rr(s){
  if(s.entry==null||s.stop_loss==null||s.tp2==null) return '—';
  const risk=Math.abs(s.entry-s.stop_loss);
  return risk? '1:'+fmt(Math.abs(s.tp2-s.entry)/risk) : '—';
}
function botCard(sym,title,icon,accent){
  const b=botInfo(sym), h=b.health||{};
  const chg=b.change_pct;
  const chgHtml = chg==null ? '' :
    `<span class="${chg>=0?'up':'down'}">${chg>=0?'▲':'▼'} ${fmt(Math.abs(chg))}%</span>
     <span class="muted">(${fmt(b.window_hours,1)}h window)</span>`;
  return `<div class="card"><h2>${icon} ${title}
    <span class="pill"><span class="dot ${statusDot(b.status,b.source)}"></span>${esc(b.status)}</span></h2>
    <div class="src">Source: ${esc(b.source)}</div>
    <div style="margin-top:8px"><span class="price">${fmt(b.last_price)}</span> ${chgHtml}</div>
    <canvas class="chart" id="chart-${sym}"></canvas>
    <div class="muted">5m candles chart · dashed line = last price · chart wahi data hai jo bot ne scan kiya</div>
    <div class="stats">
      <div class="stat"><div class="v">${esc(b.candles_scanned ?? h.candles ?? b.candles.length ?? '—')}</div><div class="l">Candles scanned</div></div>
      <div class="stat"><div class="v">${fmt(b.window_high)}</div><div class="l">Window high</div></div>
      <div class="stat"><div class="v">${fmt(b.window_low)}</div><div class="l">Window low</div></div>
      <div class="stat"><div class="v">${esc(b.signals_emitted)}</div><div class="l">Signals (session)</div></div>
      <div class="stat"><div class="v">${esc(b.polls)}</div><div class="l">Polls</div></div>
      <div class="stat"><div class="v" style="font-size:12.5px">${ist(h.last_candle_ts)}</div><div class="l">Last candle</div></div>
    </div>
    ${b.last_error?`<p class="src">Last error: ${esc(b.last_error)}</p>`:''}
  </div>`;
}
function signalsHtml(){
  const sigs=[...(STATE.active_signals||STATE.signals||[])]
    .sort((a,b)=>(b.level-a.level)||String(b.ts).localeCompare(String(a.ts)));
  if(!sigs.length) return `<p class="muted">Abhi koi active signal nahi hai.
    Setup bante hi L1 → L2 → L3 yahan dikhega.</p>`;
  const rows=sigs.map(s=>{
    const reasons=[...(s.reasons||[]),
      ...(s.remaining_conditions||[]).map(c=>'Baaki shart: '+c)];
    return `<tr><td><span class="badge l${s.level}">L${s.level}</span></td>
    <td><b>${esc(s.instrument)}</b><br><span class="${String(s.direction).toUpperCase()==='BUY'?'buy':'sell'}">${esc(s.direction)}</span></td>
    <td>${esc(s.strategy)}<br><span class="muted">${ist(s.ts)} · data: ${esc(s.data_quality||'—')}</span></td>
    <td>${fmt(s.entry)}</td><td>${fmt(s.stop_loss)}</td>
    <td>${fmt(s.tp1)} / ${fmt(s.tp2)} / ${fmt(s.tp3)}</td>
    <td>${rr(s)}</td><td>${fmt(s.invalidation)}</td>
    <td>${reasons.length?`<details><summary>Reasons dekho</summary><ul>${reasons.map(r=>`<li>${esc(r)}</li>`).join('')}</ul></details>`:'—'}</td></tr>`;
  }).join('');
  return `<div class="tblwrap"><table><tr><th>Level</th><th>Instrument</th>
    <th>Strategy</th><th>Entry</th><th>SL</th><th>TP1/2/3</th><th>RR (TP2)</th>
    <th>Invalidation</th><th>Detail</th></tr>${rows}</table></div>
    <p class="muted">L1 Setup Forming · L2 Setup Confirmed · L3 Trade Activated.
    Ye alerts hain, trade ki salah nahi.</p>`;
}
function agentsHtml(){
  const names=STATE.agent_names&&STATE.agent_names.length
    ? STATE.agent_names : window.__AGENT_NAMES__;
  const byName=STATE.agents_by_name||{};
  const latest={};
  Object.values(STATE.agents||{}).forEach(reps=>(reps||[]).forEach(r=>{
    if(r.agent) latest[r.agent]=r; }));
  return `<div class="agents">`+names.map(n=>{
    const r=latest[n]||byName[n];
    if(!r) return `<div class="agent"><div class="nm">${esc(n)}</div>
      <p><span class="stance st-WAITING">WAITING</span></p>
      <p class="muted">L2/L3 setup ka intezaar hai — setup bante hi ye agent
      research context dega. Signal iske bina bhi turant jaata hai.</p></div>`;
    const conf=r.confidence==null?null:Math.round(r.confidence*100);
    return `<div class="agent"><div class="nm">${esc(n)}</div>
      <p><span class="stance st-${esc(r.stance||'NEUTRAL')}">${esc(r.stance||'NEUTRAL')}</span>
      ${conf==null?'':`<span class="muted"> evidence ${conf}%</span>`}</p>
      ${conf==null?'':`<div class="confbar"><i style="width:${conf}%"></i></div>`}
      <p class="muted">${esc(r.summary||'')}</p>
      ${r.setup_id?`<p class="muted">Setup: ${esc(r.setup_id)}</p>`:''}</div>`;
  }).join('')+`</div>
  <p class="muted">7 agents sirf research/risk context dete hain — entry signal
  deterministic strategy engine se turant jaata hai, agents kabhi block ya
  delay nahi karte. Confidence evidence ki taakat hai, jeet ki guarantee nahi.</p>`;
}
function paperHtml(){
  const p=STATE.paper||{};
  const by=p.by_strategy||{};
  const names=Object.keys(by);
  const maxAbs=Math.max(1,...names.map(n=>Math.abs(by[n].net_r||0)));
  const bars=names.length?names.map(n=>{const b=by[n];
    const w=Math.round(Math.abs(b.net_r||0)/maxAbs*100);
    return `<div class="bar-row"><span>${esc(n)}</span>
      <span class="bar"><i style="width:${w}%;background:${(b.net_r||0)>=0?'#22c55e':'#ef4444'}"></i></span>
      <span>${fmt(b.net_r)}R (${esc(b.trades)})</span></div>`;}).join('')
    : '<p class="muted">Strategy-wise breakdown closed paper trades ke baad aayega.</p>';
  const trades=STATE.paper_trades||[];
  const trows=trades.length?`<div class="tblwrap"><table>
    <tr><th>Instrument</th><th>Strategy</th><th>Dir</th><th>Entry</th>
    <th>SL</th><th>Status</th><th>Exit</th><th>R</th></tr>${
    trades.map(t=>`<tr><td>${esc(t.instrument)}</td><td>${esc(t.strategy)}</td>
    <td class="${String(t.direction).toUpperCase()==='BUY'?'buy':'sell'}">${esc(t.direction)}</td>
    <td>${fmt(t.entry)}</td><td>${fmt(t.stop_loss)}</td><td>${esc(t.status)}</td>
    <td>${esc(t.exit_reason||'—')}</td>
    <td>${t.r_multiple==null?'—':fmt(t.r_multiple)+'R'}</td></tr>`).join('')}
    </table></div>`:'<p class="muted">Abhi koi paper trade nahi hai.</p>';
  return `<div class="stats">
    <div class="stat"><div class="v">${esc(p.open_trades??0)}</div><div class="l">Open paper</div></div>
    <div class="stat"><div class="v">${esc(p.closed_trades??0)}</div><div class="l">Closed paper</div></div>
    <div class="stat"><div class="v">${fmt(p.net_r)}R</div><div class="l">Net R (simulated)</div></div>
    <div class="stat"><div class="v" style="font-size:12.5px">${esc(p.win_rate_label||'INSUFFICIENT SAMPLE')}</div><div class="l">Win rate</div></div>
    </div>
    <canvas class="chart small" id="equity"></canvas>
    <h3>Strategy-wise paper R</h3>${bars}${trows}
    <p class="muted">Paper trading simulated hai — asli paisa nahi lagta.
    100 closed trades se pehle win-rate ka koi daava nahi.</p>`;
}
function historyHtml(){
  const h=STATE.signal_history||[];
  if(!h.length) return '<p class="muted">Signal history khaali hai.</p>';
  return `<div class="tblwrap"><table><tr><th>Time</th><th>Instrument</th>
   <th>Level</th><th>Dir</th><th>Strategy</th><th>Entry</th><th>Alert</th></tr>${
   h.map(r=>`<tr><td>${ist(r.ts)}</td><td>${esc(r.instrument)}</td>
   <td><span class="badge l${r.level}">L${esc(r.level)}</span></td>
   <td class="${String(r.direction).toUpperCase()==='BUY'?'buy':'sell'}">${esc(r.direction)}</td>
   <td>${esc(r.strategy)}</td><td>${fmt(r.entry)}</td>
   <td>${r.risk_blocked?'BLOCKED: '+esc(r.block_reason||''):r.alert_sent?'bheja gaya':'—'}</td></tr>`).join('')}
   </table></div>`;
}
function feedLogHtml(){
  const log=STATE.feed_health_log||[];
  if(!log.length) return '<p class="muted">Feed log abhi khaali hai.</p>';
  return `<div class="tblwrap"><table><tr><th>Time</th><th>Symbol</th>
   <th>Status</th><th>Source</th><th>Detail</th></tr>${
   log.slice(0,15).map(r=>`<tr><td>${ist(r.recorded_at)}</td>
   <td>${esc(r.symbol)}</td>
   <td><span class="dot ${statusDot(r.status,r.source)}" style="display:inline-block"></span> ${esc(r.status)}</td>
   <td class="src">${esc(r.source)}</td><td class="muted">${esc(r.detail||'')}</td></tr>`).join('')}
   </table></div>`;
}
function render(){
  const btc=botInfo('BTCUSDT'), gold=botInfo('XAUUSD');
  const counts=STATE.signal_counts||{};
  const sigs=STATE.active_signals||STATE.signals||[];
  const paper=STATE.paper||{};
  const risk=STATE.risk||{};
  $('feedpills').innerHTML =
    [['BTC',btc],['Gold',gold]].map(([n,b])=>
      `<span class="pill"><span class="dot ${statusDot(b.status,b.source)}"></span>${n}: ${esc(b.status)}</span>`).join('')
    + `<span class="pill">Risk: daily ${fmt(risk.daily_r)}R · losses ${esc(risk.consecutive_losses??0)}${risk.emergency_stop?' · EMERGENCY STOP':''}</span>`;
  $('kpis').innerHTML = `
    <div class="kpi"><div class="v">${sigs.length}</div><div class="l">Active setups (L1 ${counts.L1||0} · L2 ${counts.L2||0} · L3 ${counts.L3||0} history)</div></div>
    <div class="kpi"><div class="v">${fmt(btc.last_price)}</div><div class="l">BTC last price (${esc(btc.source).slice(0,42)}…)</div></div>
    <div class="kpi"><div class="v">${fmt(gold.last_price)}</div><div class="l">Gold last price (${/SYNTHETIC/i.test(gold.source)?'SYNTHETIC — asli nahi':'MT5 broker'})</div></div>
    <div class="kpi"><div class="v">${fmt(paper.net_r)}R</div><div class="l">Paper net R · ${esc(paper.closed_trades??0)} closed (simulated)</div></div>
    <div class="kpi"><div class="v">7</div><div class="l">AI agents · async research, signal block nahi karte</div></div>`;
  $('bots').innerHTML = botCard('BTCUSDT','BTC Bot','₿','#f7931a')
                      + botCard('XAUUSD','Gold Bot','🥇','#eab308');
  drawCandles($('chart-BTCUSDT'), btc.candles, '#f7931a');
  drawCandles($('chart-XAUUSD'), gold.candles, '#eab308');
  $('signals').innerHTML = signalsHtml();
  $('agents').innerHTML = agentsHtml();
  $('paper').innerHTML = paperHtml();
  drawEquity($('equity'), STATE.equity_curve||[]);
  $('history').innerHTML = historyHtml();
  $('feedlog').innerHTML = feedLogHtml();
  const strat=STATE.strategies||{};
  $('strategies').innerHTML = Object.keys(strat).length
    ? '<div class="chips">'+Object.entries(strat).map(([n,on])=>
        `<span class="chip">${on?'✅':'⛔'} ${esc(n)}</span>`).join('')+'</div>'
      +'<p class="muted">Strategies read-only hain yahan — badalna ho to config se badlo.</p>'
    : '<p class="muted">Strategy state report nahi hua.</p>';
  $('updated').textContent = 'Data updated: ' +
    ist(STATE.generated_at || new Date().toISOString()) +
    (SNAPSHOT ? ' · SNAPSHOT page hai, auto-refresh band hai'
              : ' · har 15 second mein auto-refresh');
}
async function refresh(){
  if(SNAPSHOT) return;
  try{ const r=await fetch('/api/state',{cache:'no-store'});
    if(r.ok){ STATE=await r.json(); render(); } }catch(e){}
}
render();
if(!SNAPSHOT) setInterval(refresh,15000);
window.addEventListener('resize',()=>render());
"""


def _jsonable(value):
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return {k: _jsonable(v) for k, v in dataclasses.asdict(value).items()}
    if isinstance(value, dict):
        return {str(k): _jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(v) for v in value]
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    return str(value)


def state_payload(state: dict) -> dict:
    """JSON-safe dashboard state (signals/agents/candles included)."""
    payload = _jsonable(state or {})
    payload.setdefault("agent_names", AGENT_NAMES)
    payload.setdefault("alert_only", True)
    return payload


def render_dashboard(state: dict, *, snapshot: bool = False) -> str:
    payload = state_payload(state)
    initial = json.dumps(payload, default=str).replace("</", "<\\/")
    snap_banner = (
        '<div class="banner snap">SNAPSHOT — ye page ek samay ka '
        'status dikhata hai, live nahi hai. Asli live dashboard laptop '
        'par START.bat chalane se khulta hai. Gold data synthetic hai '
        'jab tak MT5 na jude.</div>' if snapshot else "")
    return f"""<!DOCTYPE html>
<html lang="hi">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>AI Trading Desk V2 — Professional Dashboard</title>
<style>{_CSS}</style>
</head>
<body>
<div class="wrap">
<header class="top">
  <h1>🤖 AI Institutional Trading Desk
  <span class="sub">BTC + Gold · 7 AI Agents · Alert-Only + Paper Trading</span></h1>
  <div class="headmeta">
    <span class="pill">🕐 <span id="clock">—</span></span>
    <span id="feedpills" class="headmeta"></span>
  </div>
</header>
<div class="banner">ALERT-ONLY — NO ORDER EXECUTION. Signals sirf manual
review ke liye hain; kuch bhi automatically trade nahi hota. Koi strategy
abhi proven profitable nahi hai.</div>
{snap_banner}
<section class="kpis" id="kpis"></section>
<section class="grid2" id="bots"></section>
<section class="card"><h2>📡 Active Signals — L1 / L2 / L3</h2>
<div id="signals"></div></section>
<section class="card"><h2>🧠 AI Research Team — 7 Agents</h2>
<div id="agents"></div></section>
<section class="card"><h2>📝 Paper Trading (simulated)</h2>
<div id="paper"></div></section>
<section class="grid2">
  <div class="card"><h2>🕘 Signal History (SQLite)</h2>
  <div id="history"></div></div>
  <div class="card"><h2>🩺 Feed Health Log</h2>
  <div id="feedlog"></div></div>
</section>
<section class="card"><h2>⚙️ Strategies</h2><div id="strategies"></div></section>
<footer><span id="updated"></span><br>
Data labels hamesha sach bolte hain: BTC spot-mirror matlab futures nahi,
SYNTHETIC matlab asli Gold data nahi, broker tick volume order flow nahi
hota. Backtest/paper numbers future profit ka vaada kabhi nahi hote.</footer>
</div>
<script>
window.__SNAPSHOT__ = {str(snapshot).lower()};
window.__AGENT_NAMES__ = {json.dumps(AGENT_NAMES)};
window.__INITIAL_STATE__ = {initial};
</script>
<script>{_JS}</script>
</body>
</html>"""


def make_server(state_provider, host: str = "127.0.0.1", port: int = 8765):
    """Return a ThreadingHTTPServer without blocking (for tests)."""
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802 - http.server API
            state = state_provider() if callable(state_provider) \
                else state_provider
            path = self.path.split("?", 1)[0]
            if path in ("/api/state", "/api/health"):
                if path == "/api/state":
                    payload = state_payload(state)
                else:
                    bots = state.get("bots", {}) or {}
                    payload = {
                        "status": "OK", "alert_only": True,
                        "bots": {sym: {
                            "source": b.get("source"),
                            "status": (b.get("health") or {}).get(
                                "status"),
                            "last_price": b.get("last_price"),
                            "polls": b.get("polls"),
                            "signals_emitted": b.get(
                                "signals_emitted")}
                            for sym, b in bots.items()
                            if isinstance(b, dict)},
                        "feed_health": _jsonable(
                            state.get("feed_health", {}))}
                body = json.dumps(payload, default=str).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            body = render_dashboard(state).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format, *args):  # keep console clean
            pass

    return ThreadingHTTPServer((host, port), Handler)


def serve(state_provider, host: str = "127.0.0.1", port: int = 8765) -> None:
    server = make_server(state_provider, host=host, port=port)
    print(f"Dashboard on http://{host}:{port} (alert-only V2, /api/state)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nDashboard stopped.")
    finally:
        server.server_close()
