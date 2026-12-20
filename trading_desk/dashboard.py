"""Neon visual-office read-only trading-desk dashboard (V3).

Original canvas/CSS art only — no external images, no CDN, no copied
artwork/branding, works fully offline (i3 laptop / iPad / phone).

V3 hero: a neon purple/blue isometric AI trading office (960x540
logical canvas) with two wall charts (BTC + Gold, real state candles,
BSL/SSL + FVG/entry-zone levels), six robot agents with headsets at
labelled desks in two rows, the Strategy Supervisor at a big
front-centre desk, a lounge, server rack and neon floor grid.

The office is EVENT-DRIVEN, not decoration: avatar positions/states
are derived deterministically from ``STATE.events`` (agent_started /
handoff / agent_finished / risk_check / signal_alert ...) by the pure
``deriveAgentStates(events, nowMs)`` JS function. Agents walk from
the lounge to their desk, type while working, hand off glowing
envelope packets, show their stance, then walk back to the lounge.
Live mode polls ``/api/state`` every 4s (full section re-render
throttled to 15s); snapshot mode replays the latest event sequence
time-compressed once on load, then settles, labelled SNAPSHOT.

Alert-only: NO order controls, NO real-money/deposit UI anywhere.
Data-source labels (spot mirror / SYNTHETIC / MT5) are shown exactly
as the runtime reports them; nothing claims profitability.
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

# Only these config keys may ever reach the page (never secrets).
_CONFIG_KEYS = ("alert_only", "paper", "poll_seconds",
                "telegram_configured", "btc_source", "gold_source")

_CSS = """
:root{--bg:#07051a;--panel:#14102e;--panel2:#1c1742;--line:#352b6e;
--text:#eef0ff;--muted:#a5a3d6;--green:#22c55e;--red:#ef4444;
--amber:#f59e0b;--blue:#3b82f6;--cyan:#22d3ee;--gold:#eab308;
--violet:#8b5cf6;--pink:#ec4899}
*{box-sizing:border-box}html{scroll-behavior:smooth}
body{margin:0;padding-bottom:74px;color:var(--text);
background:radial-gradient(1100px 520px at 50% -80px,#2a1a6e 0,
#120b38 46%,var(--bg) 100%);
font-family:system-ui,-apple-system,'Segoe UI',Roboto,sans-serif}
.wrap{max-width:1440px;margin:0 auto;padding:16px}
header.top{display:flex;flex-wrap:wrap;gap:12px;align-items:center;
justify-content:space-between;padding:14px 18px;
background:linear-gradient(135deg,#22165c,#120b38);
border:1px solid var(--line);border-radius:16px;
box-shadow:0 0 24px rgba(139,92,246,.35)}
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
/* --- V3 top KPI strip --- */
.kpistrip{display:grid;grid-template-columns:repeat(auto-fit,
minmax(165px,1fr));gap:12px;margin:12px 0}
.kpi{background:linear-gradient(160deg,var(--panel2),var(--panel));
border:1px solid var(--line);border-radius:14px;padding:12px 14px;
box-shadow:0 0 14px rgba(59,130,246,.16)}
.kpi .v{font-size:25px;font-weight:800}.kpi .l{color:var(--muted);
font-size:12.5px;margin-top:2px;line-height:1.45}
.livepill{display:inline-flex;align-items:center;gap:7px;font-weight:900;
letter-spacing:.06em;color:#86efac}
.livepill .dot{background:var(--green);box-shadow:0 0 10px var(--green);
animation:pulse 1.6s ease-in-out infinite}
.livepill.snap{color:#fde68a}.livepill.snap .dot{background:var(--amber);
box-shadow:0 0 10px var(--amber);animation:none}
@keyframes pulse{50%{opacity:.35}}
@media(prefers-reduced-motion:reduce){.livepill .dot{animation:none}
html{scroll-behavior:auto}}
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
background:#0b0826;border:1px solid var(--line);border-radius:10px}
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
.confbar{height:6px;background:#0b0826;border-radius:99px;margin:8px 0;
overflow:hidden}.confbar i{display:block;height:100%;background:var(--cyan)}
.chips{display:flex;gap:8px;flex-wrap:wrap}
.chip{padding:6px 12px;border-radius:999px;border:1px solid var(--line);
background:var(--panel2);font-size:12.5px}
.bar-row{display:grid;grid-template-columns:170px 1fr 70px;gap:10px;
align-items:center;font-size:13px;margin:6px 0}
.bar{height:12px;background:#0b0826;border-radius:99px;overflow:hidden}
.bar i{display:block;height:100%}
footer{color:var(--muted);font-size:12.5px;line-height:1.7;padding:6px 4px 24px}
/* --- ticker + paper HUD (kept from V2.2) --- */
.ticker{display:flex;gap:0;overflow:hidden;background:#0a0620;
border:1px solid var(--line);border-radius:12px;margin:12px 0;
font-family:ui-monospace,Menlo,Consolas,monospace}
.ticker .track{display:flex;gap:44px;padding:10px 18px;white-space:nowrap;
animation:tick 26s linear infinite}
.ticker:hover .track{animation-play-state:paused}
@keyframes tick{from{transform:translateX(0)}to{transform:translateX(-50%)}}
@media(prefers-reduced-motion:reduce){.ticker .track{animation:none}}
.ticker b{letter-spacing:.04em}.ticker .src2{color:var(--amber);
font-size:11.5px}
.agent{border-left:5px solid var(--ac,#3b82f6);position:relative}
.agent .ahead{display:flex;gap:10px;align-items:center}
canvas.avatar{width:44px;height:44px;image-rendering:pixelated;
background:#0b0826;border:1px solid var(--line);border-radius:8px;flex:none}
.agent .role{color:var(--ac);font-family:ui-monospace,Menlo,monospace;
font-size:12px;letter-spacing:.08em;text-transform:uppercase}
.agent.glow{box-shadow:0 0 14px var(--ac)}
.paperhud{display:flex;flex-wrap:wrap;gap:14px;align-items:center;
justify-content:space-between;background:#0a0620;border:1px solid var(--line);
border-radius:14px;padding:14px 18px;margin-bottom:14px;
font-family:ui-monospace,Menlo,Consolas,monospace}
.paperhud .bal{font-size:30px;font-weight:800;color:var(--green)}
.paperhud .bal.neg{color:var(--red)}
.paperhud .lab{color:var(--muted);font-size:12px;letter-spacing:.1em}
/* --- V3 visual office hero + side panels --- */
.officegrid{display:grid;grid-template-columns:minmax(0,2.35fr)
minmax(270px,1fr);gap:14px;align-items:start}
@media(max-width:1020px){.officegrid{grid-template-columns:1fr}}
.office-card{background:linear-gradient(180deg,#1d1450,#0d0930);
border:2px solid #4c2f9e;border-radius:18px;padding:12px;margin-bottom:14px;
box-shadow:0 0 0 2px #07051a,0 0 34px rgba(139,92,246,.45),
0 0 70px rgba(34,211,238,.14)}
.office-card h2{margin:2px 4px 8px;font-size:16px;letter-spacing:.05em}
canvas#office{width:100%;height:auto;display:block;border-radius:12px;
image-rendering:pixelated;background:#171040}
.sidecol .card{margin-bottom:14px}
.task{display:flex;gap:10px;align-items:center;padding:9px 10px;
border:1px solid var(--line);border-radius:12px;margin:8px 0;
background:var(--panel2);font-size:14px}
.task .ic{width:26px;height:26px;flex:none;display:grid;place-items:center;
border-radius:50%;border:2px solid var(--line);font-weight:900}
.task.done .ic{background:#14532d;border-color:var(--green);color:#86efac}
.task.active{border-color:var(--cyan);box-shadow:0 0 12px rgba(34,211,238,.35)}
.task.active .ic{border-color:var(--cyan);color:var(--cyan)}
.spin{display:inline-block;animation:spin 1s linear infinite}
@keyframes spin{to{transform:rotate(360deg)}}
@media(prefers-reduced-motion:reduce){.spin{animation:none}}
.task.waiting{opacity:.62}.task .st{margin-left:auto;color:var(--muted);
font-size:11.5px;font-weight:800;letter-spacing:.05em}
.feedlist{list-style:none;margin:8px 0 0;padding:0}
.feedlist li{display:flex;gap:9px;padding:8px 2px;
border-bottom:1px solid var(--line);font-size:13px;line-height:1.45}
.feedlist .tm{color:var(--muted);font-size:11.5px;white-space:nowrap;
padding-top:2px}.feedlist .ic{flex:none}
.drybadge{background:#854d0e;color:#fde68a}
.sentbadge{background:#14532d;color:#86efac}
.blockbadge{background:#7f1d1d;color:#fca5a5}
.kv{display:grid;grid-template-columns:repeat(auto-fit,minmax(190px,1fr));
gap:10px;margin-top:10px}
.kv .stat .v{font-size:14px;word-break:break-word}
/* --- V3 bottom nav --- */
nav.bottomnav{position:fixed;left:50%;transform:translateX(-50%);
bottom:10px;z-index:50;display:flex;gap:2px;max-width:96vw;overflow-x:auto;
background:rgba(16,10,48,.94);border:1px solid #4c2f9e;border-radius:999px;
padding:6px;box-shadow:0 6px 30px rgba(0,0,0,.55),
0 0 22px rgba(139,92,246,.4)}
nav.bottomnav a{color:var(--muted);text-decoration:none;font-size:12.5px;
font-weight:800;letter-spacing:.03em;padding:8px 13px;border-radius:999px;
white-space:nowrap}
nav.bottomnav a:hover,nav.bottomnav a:focus{color:#fff;
background:linear-gradient(135deg,#7c3aed,#2563eb)}
section{scroll-margin-top:14px}
"""

_JS = r"""
const SNAPSHOT = window.__SNAPSHOT__ === true;
let STATE = window.__INITIAL_STATE__ || {};
const POLL_MS = 4000;          /* live /api/state poll */
const FULL_RENDER_MS = 15000;  /* full section re-render throttle */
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
const istTime = ts => { if(!ts) return '—'; const d=new Date(ts);
  return isNaN(d)?esc(ts):d.toLocaleTimeString('en-IN',
    {timeZone:'Asia/Kolkata',hour:'2-digit',minute:'2-digit',
     second:'2-digit',hour12:true}); };
function clock(){ const el=$('clock'); if(el) el.textContent =
  new Date().toLocaleString('en-IN',{timeZone:'Asia/Kolkata',
  weekday:'short',day:'2-digit',month:'short',hour:'2-digit',
  minute:'2-digit',second:'2-digit',hour12:true}) + ' IST'; }
setInterval(clock,1000); clock();

/*DERIVE-START*/
/* Pure event -> avatar state machine. No DOM, deterministic from
   event timestamps; extracted and unit-tested under node.
   States: idle (lounge) | walking_to_desk | working | handoff |
   returning. Timings in ms of event-time. */
const DERIVE_AGENT_NAMES = ["Technical Analyst","Liquidity Analyst",
  "Order Flow Analyst","Quantitative Analyst","Risk Management Analyst",
  "Macro Research Analyst","Strategy Supervisor"];
const DERIVE_ROLE_LABEL = {"Technical Analyst":"SCANNING",
  "Liquidity Analyst":"ANALYZING","Order Flow Analyst":"MONITORING",
  "Quantitative Analyst":"TESTING","Risk Management Analyst":"ANALYZING",
  "Macro Research Analyst":"UPDATING","Strategy Supervisor":"COORDINATING"};
const WALK_MS = 2600, HANDOFF_MS = 3200, LINGER_MS = 4500,
      RETURN_MS = 2600;
function deriveEventMs(ev){
  if(!ev) return NaN;
  if(typeof ev.ts === 'number') return ev.ts < 1e12 ? ev.ts*1000 : ev.ts;
  const t = Date.parse(ev.ts); return isNaN(t) ? NaN : t;
}
function deriveAgentStates(events, nowMs){
  const out = {};
  DERIVE_AGENT_NAMES.forEach(n => { out[n] = {state:'idle',
    statusLabel:'IDLE', sinceTs:null, stance:null, progress:0,
    to:null, from:null}; });
  const evs = (events||[]).map(ev => ({ev, t:deriveEventMs(ev)}))
    .filter(x => !isNaN(x.t) && x.t <= nowMs)
    .sort((a,b) => a.t - b.t);
  /* Per agent, replay only its latest activity episode. */
  const ep = {};  /* name -> {start, finish, stance, handoff:{t,to,from}} */
  const begin = (name,t) => { if(out[name] && (!ep[name] ||
      ep[name].finish !== null && t >= ep[name].finish))
      ep[name] = {start:t, finish:null, stance:null, handoff:null}; };
  evs.forEach(({ev,t}) => {
    const meta = ev.meta || {};
    const agent = ev.agent || null;
    if(ev.type === 'agent_started' || ev.type === 'risk_check' ||
       ev.type === 'signal_alert'){
      if(agent) begin(agent,t);
      else if(ev.type === 'signal_alert') begin('Strategy Supervisor',t);
    } else if(ev.type === 'scan_started'){
      begin(agent || 'Technical Analyst',t);
    } else if(ev.type === 'setup_detected'){
      begin(agent || 'Strategy Supervisor',t);
    } else if(ev.type === 'handoff'){
      const to = meta.to || null;
      if(agent && out[agent]){
        if(!ep[agent] || ep[agent].finish !== null)
          ep[agent] = {start:t-WALK_MS, finish:null, stance:null,
                       handoff:null};
        ep[agent].handoff = {t:t, to:to, from:agent};
      }
      if(to && out[to]) begin(to,t);  /* receiver walks to desk */
    } else if(ev.type === 'agent_finished'){
      if(agent && out[agent]){
        if(!ep[agent]) ep[agent] = {start:t-WALK_MS, finish:null,
                                     stance:null, handoff:null};
        ep[agent].finish = t;
        ep[agent].stance = meta.stance || ev.stance || null;
      }
    }
  });
  DERIVE_AGENT_NAMES.forEach(name => {
    const e = ep[name]; if(!e) return;
    const role = DERIVE_ROLE_LABEL[name];
    const s = out[name]; s.stance = e.stance;
    if(e.handoff && nowMs >= e.handoff.t &&
       nowMs < e.handoff.t + HANDOFF_MS &&
       (e.finish === null || e.finish > e.handoff.t)){
      s.state = 'handoff'; s.statusLabel = 'HANDOFF';
      s.sinceTs = e.handoff.t; s.to = e.handoff.to;
      s.from = e.handoff.from;
      s.progress = (nowMs - e.handoff.t) / HANDOFF_MS;
    } else if(e.finish !== null && nowMs >= e.finish){
      const dt = nowMs - e.finish;
      if(dt < LINGER_MS){ s.state = 'working';
        s.statusLabel = e.stance || 'DONE'; s.sinceTs = e.finish;
        s.progress = 1; }
      else if(dt < LINGER_MS + RETURN_MS){ s.state = 'returning';
        s.statusLabel = 'RETURNING'; s.sinceTs = e.finish + LINGER_MS;
        s.progress = (dt - LINGER_MS) / RETURN_MS; }
      else { s.state = 'idle'; s.statusLabel = 'IDLE';
        s.sinceTs = e.finish + LINGER_MS + RETURN_MS; s.progress = 0; }
    } else if(nowMs < e.start + WALK_MS){
      s.state = 'walking_to_desk'; s.statusLabel = role;
      s.sinceTs = e.start;
      s.progress = Math.max(0,(nowMs - e.start) / WALK_MS);
    } else { s.state = 'working'; s.statusLabel = role;
      s.sinceTs = e.start; s.progress = 1; }
  });
  return out;
}
/*DERIVE-END*/
if(typeof window !== 'undefined')
  window.__deriveAgentStates = deriveAgentStates;

function botInfo(sym){
  const bots = STATE.bots || {};
  const b = bots[sym] || {};
  const health = b.health || (STATE.feed_health||{})[sym] ||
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
function srcTag(sym,b){
  if(sym==='XAUUSD') return /SYNTHETIC/i.test(b.source)
    ? 'SYNTHETIC — asli nahi' : /MT5/i.test(b.source)
    ? 'Exness MT5' : 'source check karo';
  return /spot/i.test(b.source) ? 'spot mirror' : 'Binance public';
}
function drawCandles(cv, candles, accent){
  if(!cv) return;
  const dpr = window.devicePixelRatio||1;
  const W = cv.clientWidth, H = cv.clientHeight;
  if(!W || !H) return;
  cv.width=W*dpr; cv.height=H*dpr;
  const x=cv.getContext('2d'); x.scale(dpr,dpr);
  x.fillStyle='#0b0826'; x.fillRect(0,0,W,H);
  if(!candles || candles.length<2){
    x.fillStyle='#a5a3d6'; x.font='13px system-ui';
    x.fillText('Chart data abhi nahi hai — bot poll ke baad aayega',14,H/2);
    return; }
  const pad={l:8,r:64,t:12,b:20};
  let hi=-1e18, lo=1e18;
  candles.forEach(c=>{hi=Math.max(hi,c.high);lo=Math.min(lo,c.low);});
  const span=(hi-lo)||1; hi+=span*.06; lo-=span*.06;
  const Y=v=>pad.t+(hi-v)/(hi-lo)*(H-pad.t-pad.b);
  x.strokeStyle='#2a2170'; x.fillStyle='#a5a3d6'; x.font='11px system-ui';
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
  if(!W || !H) return;
  cv.width=W*dpr; cv.height=H*dpr;
  const x=cv.getContext('2d'); x.scale(dpr,dpr);
  x.fillStyle='#0b0826'; x.fillRect(0,0,W,H);
  x.fillStyle='#a5a3d6'; x.font='12px system-ui';
  if(!curve || !curve.length){
    x.fillText('Paper equity curve: abhi koi closed paper trade nahi hai',
               14,H/2); return; }
  const vals=[0,...curve.map(p=>p.cum_r)];
  let hi=Math.max(...vals), lo=Math.min(...vals);
  if(hi===lo){hi+=1;lo-=1;}
  const pad={l:10,r:52,t:12,b:18};
  const X=i=>pad.l+i/(vals.length-1||1)*(W-pad.l-pad.r);
  const Y=v=>pad.t+(hi-v)/(hi-lo)*(H-pad.t-pad.b);
  x.strokeStyle='#475569'; x.setLineDash([4,4]);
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
/* --- agent meta: original art, no images --- */
const AGENT_META=[
 {short:'TECH', desk:'Technical', color:'#38bdf8', skin:'#f2c79b', hair:'#1f2937', shirt:'#0284c7'},
 {short:'LIQ',  desk:'Liquidity', color:'#f472b6', skin:'#e8b08a', hair:'#581c87', shirt:'#db2777'},
 {short:'FLOW', desk:'Order Flow', color:'#34d399', skin:'#c68642', hair:'#111827', shirt:'#059669'},
 {short:'QUANT',desk:'Quantitative', color:'#a78bfa', skin:'#f2c79b', hair:'#7c2d12', shirt:'#7c3aed'},
 {short:'RISK', desk:'Risk Manager', color:'#fb923c', skin:'#8d5524', hair:'#000000', shirt:'#ea580c'},
 {short:'MACRO',desk:'Macro Research', color:'#facc15', skin:'#e8b08a', hair:'#374151', shirt:'#ca8a04'},
 {short:'CHIEF',desk:'Strategy Supervisor', color:'#f8fafc', skin:'#f2c79b', hair:'#e5e7eb', shirt:'#334155'}];
function agentNames(){
  return (STATE.agent_names&&STATE.agent_names.length)
    ? STATE.agent_names : window.__AGENT_NAMES__;
}
function agentReport(name){
  const byName=STATE.agents_by_name||{}; let found=byName[name]||null;
  Object.values(STATE.agents||{}).forEach(reps=>(reps||[]).forEach(r=>{
    if(r.agent===name) found=r; }));
  return found;
}
function drawAvatar(cv, meta, stance, frame){
  if(!cv) return; const x=cv.getContext('2d');
  cv.width=22; cv.height=22; const P=(a,b,w,h,c)=>{x.fillStyle=c;
    x.fillRect(a,b,w,h);};
  P(0,0,22,22,'#0b0826');
  P(4,18,14,4,meta.shirt); P(9,16,4,3,meta.skin);
  P(5,4,12,12,meta.skin);
  P(5,3,12,4,meta.hair); P(5,7,2,5,meta.hair); P(15,7,2,5,meta.hair);
  const blink=(frame%40)>36;
  if(blink){ P(7,10,3,1,'#111827'); P(12,10,3,1,'#111827'); }
  else{ P(8,9,2,3,'#111827'); P(12,9,2,3,'#111827'); }
  P(7,8,3,1,'#111827'); P(12,8,3,1,'#111827');
  if(stance==='SUPPORTS'){ P(9,13,4,1,'#166534'); P(8,12,1,1,'#166534');
    P(13,12,1,1,'#166534'); }
  else if(stance==='CAUTION'){ P(9,14,4,1,'#991b1b'); }
  else P(9,13,4,1,'#7c4a2d');
  P(4,18,14,1,meta.color); P(18,2,2,2,meta.color);
}
function tickerHtml(){
  const btc=botInfo('BTCUSDT'), gold=botInfo('XAUUSD');
  const sigs=STATE.active_signals||STATE.signals||[];
  const item=(sym,b,extra)=>{ const chg=b.change_pct;
    return `<span><b>${sym}</b> ${fmt(b.last_price)} `+
    (chg==null?'':`<span class="${chg>=0?'up':'down'}">${chg>=0?'▲':'▼'} ${fmt(Math.abs(chg))}%</span>`)+
    ` <span class="src2">${extra}</span></span>`; };
  const row=item('BTC/USDT',btc,srcTag('BTCUSDT',btc))+
    item('XAU/USD',gold,srcTag('XAUUSD',gold))+
    `<span><b>SETUPS</b> ${sigs.length} active</span>`+
    `<span><b>PAPER</b> ${fmt((STATE.paper||{}).net_r)}R simulated</span>`+
    `<span><b>MODE</b> ALERT-ONLY</span>`;
  return `<div class="track">${row}${row}</div>`;
}
function paperHudHtml(){
  const p=STATE.paper||{}; const net=p.net_r||0;
  return `<div><div class="lab">PAPER BALANCE · SIMULATED (asli paisa nahi)</div>
    <div class="bal ${net<0?'neg':''}">${net>=0?'+':''}${fmt(net)}R</div></div>
    <div class="muted">open ${esc(p.open_trades??0)} · closed ${esc(p.closed_trades??0)}
    · win ${esc(p.wins??0)} / loss ${esc(p.losses??0)}<br>
    ${esc(p.win_rate_label||'INSUFFICIENT SAMPLE')} · real-money
    option yahan hai hi nahi</div>`;
}
/* --- V3 KPI strip --- */
function signalsToday(){
  const today=new Date().toLocaleDateString('en-CA',
    {timeZone:'Asia/Kolkata'});
  const rows=[...(STATE.signal_history||[]),
              ...(STATE.active_signals||[])];
  const seen=new Set(); let n=0;
  rows.forEach(r=>{ if(!r.ts) return;
    const d=new Date(r.ts); if(isNaN(d)) return;
    if(d.toLocaleDateString('en-CA',{timeZone:'Asia/Kolkata'})!==today)
      return;
    const key=(r.setup_id||'')+'|'+r.ts+'|'+(r.level||'');
    if(!seen.has(key)){ seen.add(key); n++; } });
  return n;
}
function kpiHtml(){
  const btc=botInfo('BTCUSDT'), gold=botInfo('XAUUSD');
  const sigs=STATE.active_signals||STATE.signals||[];
  const counts=STATE.signal_counts||{};
  const priceKpi=(sym,b,label)=>{ const chg=b.change_pct;
    return `<div class="kpi"><div class="l"><b>${label}</b> · ${esc(srcTag(sym,b))}</div>
    <div class="v">${fmt(b.last_price)}
    ${chg==null?'':`<span class="${chg>=0?'up':'down'}" style="font-size:15px">${chg>=0?'▲':'▼'} ${fmt(Math.abs(chg))}%</span>`}</div>
    <div class="l">${esc(b.source)}</div></div>`; };
  return `<div class="kpi"><div class="v"><span class="livepill${SNAPSHOT?' snap':''}">
    <span class="dot"></span>${SNAPSHOT?'SNAPSHOT':'SYSTEM LIVE'}</span></div>
    <div class="l">${SNAPSHOT?'event replay chal raha hai, phir office settle hoga'
      :'har 4 second mein state poll · alert-only'} · ${esc(STATE.version||'V3')}</div></div>`
    + priceKpi('BTCUSDT',btc,'BTC/USDT')
    + priceKpi('XAUUSD',gold,'XAU/USD')
    + `<div class="kpi"><div class="l"><b>SIGNALS</b> today / active</div>
    <div class="v">${signalsToday()} / ${sigs.length}</div>
    <div class="l">history L1 ${counts.L1||0} · L2 ${counts.L2||0} · L3 ${counts.L3||0}</div></div>`;
}
/* --- V3 task queue / telegram / activity --- */
const TASK_STAGES=[['scan','Scan Setups'],['analyze','Analyze Flow'],
  ['risk','Risk Check'],['signal','Final Signal']];
function deriveTaskQueue(){
  if(Array.isArray(STATE.task_queue) && STATE.task_queue.length)
    return TASK_STAGES.map(([stage,label])=>{
      const q=STATE.task_queue.find(t=>t.stage===stage)||{};
      return {stage, label:q.label||label,
              status:['done','active','waiting'].includes(q.status)
                ? q.status : 'waiting'}; });
  const evs=STATE.events||[];
  const has=t=>evs.some(e=>e.type===t);
  const lastIdx=t=>{ let i=-1; evs.forEach((e,j)=>{if(e.type===t)i=j;});
    return i; };
  const st={scan:'waiting',analyze:'waiting',risk:'waiting',
            signal:'waiting'};
  if(has('scan_completed')) st.scan='done';
  else if(has('scan_started')) st.scan='active';
  if(has('agent_finished')) st.analyze='done';
  else if(has('agent_started')||has('handoff')) st.analyze='active';
  if(has('risk_check')) st.risk =
    lastIdx('signal_alert')>lastIdx('risk_check') ? 'done' : 'active';
  if(has('signal_alert')) st.signal='done';
  else if(st.risk==='active'||st.risk==='done') st.signal='active';
  return TASK_STAGES.map(([stage,label])=>
    ({stage,label,status:st[stage]}));
}
function taskQueueHtml(){
  return deriveTaskQueue().map(t=>`<div class="task ${t.status}">
    <span class="ic">${t.status==='done'?'✓':t.status==='active'
      ?'<span class="spin">◌</span>':'○'}</span>
    <span>${esc(t.label)}</span>
    <span class="st">${t.status.toUpperCase()}</span></div>`).join('')
    + `<p class="muted">Queue asli backend events se banti hai —
       scan → agents → risk → signal. Signal agents ke bina bhi
       turant jaata hai; agents kabhi block nahi karte.</p>`;
}
function telegramAlerts(){
  if(Array.isArray(STATE.telegram_alerts) && STATE.telegram_alerts.length)
    return STATE.telegram_alerts;
  return [...(STATE.events||[])]
    .filter(e=>e.type==='signal_alert').reverse();
}
function telegramHtml(){
  const alerts=telegramAlerts().slice(0,8);
  if(!alerts.length) return `<p class="muted">Abhi koi Telegram alert
    nahi gaya hai. L2/L3 signal bante hi alert yahan dikhega —
    dry-run mode mein badge ke saath, taaki galti se asli alert
    samajh na liya jaaye.</p>`;
  return '<ul class="feedlist">'+alerts.map(a=>{
    const meta=a.meta||{};
    const badge=meta.dry_run
      ? '<span class="badge drybadge">DRY-RUN</span>'
      : meta.sent ? '<span class="badge sentbadge">SENT</span>'
      : '<span class="badge l1">QUEUED</span>';
    return `<li><span class="ic">✈️</span><span>${badge}
      ${esc(a.message||((a.instrument||'')+' signal alert'))}
      ${a.level?`<span class="badge l${a.level}">L${esc(a.level)}</span>`:''}
      <br><span class="tm">${ist(a.ts)}</span></span></li>`; }).join('')
    +'</ul>';
}
const EVENT_ICON={scan_started:'🔍',scan_completed:'✅',
  setup_detected:'🎯',agent_started:'▶️',agent_finished:'🏁',
  handoff:'✉️',risk_check:'🛡️',signal_alert:'📡',paper_opened:'📝',
  paper_closed:'💼',feed_error:'⚠️',feed_recovered:'💚'};
function activityHtml(){
  const evs=[...(STATE.events||[])].reverse().slice(0,20);
  if(!evs.length) return `<p class="muted">Abhi koi backend event
    nahi aaya hai. Scan/agent/handoff events aate hi office ke
    avatars unhi events par chalenge — yahi feed uska saboot hai.</p>`;
  return '<ul class="feedlist">'+evs.map(e=>`<li>
    <span class="ic">${EVENT_ICON[e.type]||'•'}</span>
    <span>${esc(e.message||e.type)}
    ${e.agent?`<span class="muted">· ${esc(e.agent)}</span>`:''}
    ${(e.meta&&e.meta.to)?`<span class="muted">→ ${esc(e.meta.to)}</span>`:''}
    <br><span class="tm">${istTime(e.ts)} IST · ${esc(e.type)}</span>
    </span></li>`).join('')+'</ul>';
}
function settingsHtml(){
  const c=STATE.config_summary||{};
  const btc=botInfo('BTCUSDT'), gold=botInfo('XAUUSD');
  const yn=v=>v===undefined||v===null?'report nahi hua':v?'ON / haan':'OFF / nahi';
  const rows=[
    ['Mode', (c.alert_only??STATE.alert_only??true)
      ? 'ALERT-ONLY (koi order execution nahi)' : 'check karo'],
    ['Paper trading', yn(c.paper ?? true)+' (simulated)'],
    ['Poll interval', c.poll_seconds!=null
      ? esc(c.poll_seconds)+' second' : 'report nahi hua'],
    ['Telegram configured', yn(c.telegram_configured)],
    ['BTC source', esc(c.btc_source||btc.source)],
    ['Gold source', esc(c.gold_source||gold.source)],
    ['Version', esc(STATE.version||'V3')]];
  return '<div class="kv">'+rows.map(([k,v])=>
    `<div class="stat"><div class="v">${v}</div>
     <div class="l">${esc(k)}</div></div>`).join('')+'</div>'
    + `<p class="muted">Settings read-only hain yahan — badalna ho to
       laptop par config/.env se badlo. Token/secret kabhi is page
       par nahi dikhta.</p>`;
}
function backtestHtml(){
  const p=STATE.paper||{};
  const strat=STATE.strategies||{};
  const chips=Object.keys(strat).length
    ? '<div class="chips">'+Object.entries(strat).map(([n,on])=>
        `<span class="chip">${on?'✅':'⛔'} ${esc(n)}</span>`).join('')
      +'</div>' : '';
  return chips+`<div class="stats">
    <div class="stat"><div class="v">${esc(p.closed_trades??0)}</div><div class="l">Closed paper trades</div></div>
    <div class="stat"><div class="v">${fmt(p.net_r)}R</div><div class="l">Paper net R (simulated)</div></div>
    <div class="stat"><div class="v" style="font-size:12.5px">${esc(p.win_rate_label||'INSUFFICIENT SAMPLE')}</div><div class="l">Win rate label</div></div>
    </div>
    <p class="muted">Backtest report project ke
    <b>docs/BACKTEST_REPORT.md</b> mein hai — wahi asli numbers ka
    source hai, is page par koi backtest number invent nahi kiya
    jaata. Koi strategy abhi proven profitable nahi hai; paper/backtest
    results future profit ka vaada nahi hote.</p>`;
}
/* --- V3 visual office: original canvas art, event-driven avatars --- */
const OFFICE={frame:0,last:0,raf:0,replay:null};
const DESK_POS=[ /* avatar centre at desk, 960x540 logical */
  {x:300,y:348},{x:540,y:348},{x:780,y:348},
  {x:300,y:458},{x:540,y:458},{x:780,y:458},
  {x:540,y:516}];                       /* supervisor, front-centre */
const HOME_POS=[ /* lounge spots, left side */
  {x:64,y:322},{x:112,y:356},{x:64,y:390},{x:112,y:424},
  {x:64,y:458},{x:112,y:492},{x:64,y:518}];
function setupReplay(){
  if(!SNAPSHOT) return;
  const times=(STATE.events||[]).map(deriveEventMs)
    .filter(t=>!isNaN(t)).sort((a,b)=>a-b);
  if(!times.length) return;
  const last=times[times.length-1];
  const start=Math.max(times[0], last-180000);
  const end=last+LINGER_MS+RETURN_MS+2500;
  OFFICE.replay={realStart:performance.now(), start:start-800, end,
    factor:Math.max(1,(end-start)/15000)};
}
function officeNow(){
  if(SNAPSHOT && OFFICE.replay){
    const r=OFFICE.replay;
    return Math.min(r.end, r.start +
      (performance.now()-r.realStart)*r.factor);
  }
  return Date.now();
}
function rr2(x,a,b,w,h,r){ x.beginPath();
  x.moveTo(a+r,b); x.arcTo(a+w,b,a+w,b+h,r); x.arcTo(a+w,b+h,a,b+h,r);
  x.arcTo(a,b+h,a,b,r); x.arcTo(a,b,a+w,b,r); x.closePath(); }
function poly(x,pts,c){ x.fillStyle=c; x.beginPath();
  pts.forEach((p,i)=>i?x.lineTo(p[0],p[1]):x.moveTo(p[0],p[1]));
  x.closePath(); x.fill(); }
function glowLine(x,x1,y1,x2,y2,c,alpha,w){
  x.save(); x.globalAlpha=alpha; x.strokeStyle=c; x.lineWidth=w||2;
  x.shadowColor=c; x.shadowBlur=10;
  x.beginPath(); x.moveTo(x1,y1); x.lineTo(x2,y2); x.stroke();
  x.restore(); }
function latestSignal(sym){
  const sigs=(STATE.active_signals||STATE.signals||[])
    .filter(s=>s.instrument===sym);
  return sigs.length ? sigs[sigs.length-1] : null;
}
function drawWallChart(x,rx,ry,rw,rh,sym,title,accent){
  const bot=botInfo(sym), candles=(bot.candles||[]).slice(-48);
  x.save();
  x.shadowColor=accent; x.shadowBlur=16;
  rr2(x,rx,ry,rw,rh,10); x.fillStyle='#0a0626'; x.fill();
  x.restore();
  rr2(x,rx,ry,rw,rh,10); x.strokeStyle=accent; x.lineWidth=2; x.stroke();
  x.fillStyle='#eef0ff'; x.font='bold 15px system-ui';
  x.fillText(title+' 5m',rx+14,ry+24);
  x.font='12px system-ui'; x.fillStyle='#f59e0b';
  x.fillText(srcTag(sym,bot),rx+14,ry+42);
  x.fillStyle=accent; x.font='bold 16px system-ui'; x.textAlign='right';
  x.fillText(fmt(bot.last_price),rx+rw-14,ry+24); x.textAlign='left';
  const px0=rx+12, py0=ry+52, pw=rw-92, ph=rh-66;
  if(candles.length<2){
    x.fillStyle='#a5a3d6'; x.font='13px system-ui';
    x.fillText('Candle data abhi nahi hai',px0+8,py0+ph/2); return; }
  let hi=-1e18, lo=1e18;
  candles.forEach(c=>{hi=Math.max(hi,c.high);lo=Math.min(lo,c.low);});
  const swingHi=hi, swingLo=lo, sig=latestSignal(sym);
  const bsl=sig&&sig.tp1!=null?Math.max(sig.tp1,swingHi):swingHi;
  const ssl=sig&&(sig.invalidation!=null||sig.stop_loss!=null)
    ? Math.min(sig.invalidation??sig.stop_loss,swingLo) : swingLo;
  hi=Math.max(hi,bsl); lo=Math.min(lo,ssl);
  const span=(hi-lo)||1; hi+=span*.05; lo-=span*.05;
  const Y=v=>py0+(hi-v)/(hi-lo)*ph;
  x.strokeStyle='rgba(88,70,180,.35)'; x.lineWidth=1;
  for(let i=0;i<=3;i++){ const y=py0+ph*i/3;
    x.beginPath(); x.moveTo(px0,y); x.lineTo(px0+pw,y); x.stroke(); }
  /* FVG / entry zone from latest signal levels, labelled honestly */
  if(sig && sig.entry!=null){
    const zTop=Math.max(sig.entry, sig.invalidation??sig.entry);
    const zBot=Math.min(sig.entry, sig.invalidation??sig.entry);
    const zt=Y(zTop), zb=Math.max(Y(zBot),zt+5);
    x.fillStyle='rgba(34,211,238,.20)'; x.fillRect(px0,zt,pw,zb-zt);
    x.strokeStyle='#22d3ee'; x.setLineDash([4,3]);
    x.strokeRect(px0,zt,pw,zb-zt); x.setLineDash([]);
    x.fillStyle='#67e8f9'; x.font='bold 10px system-ui';
    x.fillText('FVG/ENTRY ZONE',px0+6,zt-4);
  }
  const cw=pw/candles.length;
  candles.forEach((c,i)=>{
    const cx=px0+cw*i+cw/2, up=c.close>=c.open;
    x.strokeStyle=up?'#22c55e':'#ef4444'; x.fillStyle=x.strokeStyle;
    x.beginPath(); x.moveTo(cx,Y(c.high)); x.lineTo(cx,Y(c.low)); x.stroke();
    const t=Y(Math.max(c.open,c.close)), b=Y(Math.min(c.open,c.close));
    x.fillRect(cx-Math.max(1,cw*.3),t,Math.max(2,cw*.6),Math.max(1.5,b-t));
  });
  const level=(v,label,c)=>{
    x.strokeStyle=c; x.setLineDash([7,5]); x.lineWidth=1.6;
    x.beginPath(); x.moveTo(px0,Y(v)); x.lineTo(px0+pw,Y(v)); x.stroke();
    x.setLineDash([]); x.fillStyle=c; x.font='bold 11px system-ui';
    x.fillText(label,px0+pw+7,Y(v)+4);
    x.font='10px system-ui'; x.fillText(fmt(v,v>1000?0:1),px0+pw+7,Y(v)+17);
  };
  level(bsl,'BSL','#f472b6');
  level(ssl,'SSL','#38bdf8');
  x.fillStyle='#a5a3d6'; x.font='10px system-ui';
  x.fillText(sig?'levels: latest signal + swing':'levels: recent swing high/low',
             px0+4,ry+rh-6);
}
function drawDesk(x,cx,cy,meta,big,active,sym,seed){
  const w=big?240:176, topY=cy-34;
  if(active){ x.save(); x.shadowColor=meta.color; x.shadowBlur=22;
    rr2(x,cx-w/2-6,topY-52,w+12,104,12);
    x.strokeStyle=meta.color; x.lineWidth=2; x.stroke(); x.restore(); }
  /* isometric desk top + front */
  poly(x,[[cx-w/2,topY],[cx-w/2+16,topY-13],[cx+w/2+16,topY-13],
          [cx+w/2,topY]],'#3b2d7a');
  poly(x,[[cx-w/2,topY],[cx+w/2,topY],[cx+w/2,topY+30],
          [cx-w/2,topY+30]],'#241a55');
  glowLine(x,cx-w/2,topY,cx+w/2,topY,meta.color,active?.95:.45,2);
  /* monitors */
  [-1,1].forEach(side=>{
    const mx=cx+side*(big?58:44)-30, my=topY-52;
    rr2(x,mx,my,60,40,4); x.fillStyle='#07051a'; x.fill();
    x.strokeStyle=active?meta.color:'#4c2f9e'; x.lineWidth=2; x.stroke();
    const cs=(botInfo(sym).candles||[]).slice(-20);
    if(side<0 && cs.length>3){
      let hi=-1e18,lo=1e18;
      cs.forEach(c=>{hi=Math.max(hi,c.high);lo=Math.min(lo,c.low);});
      const sp=(hi-lo)||1;
      cs.forEach((c,i)=>{ const up=c.close>=c.open;
        x.strokeStyle=up?'#22c55e':'#ef4444';
        const cxx=mx+4+i*(52/cs.length);
        x.beginPath();
        x.moveTo(cxx,my+4+(hi-c.high)/sp*32);
        x.lineTo(cxx,my+4+(hi-c.low)/sp*32); x.stroke(); });
    }else{
      for(let r=0;r<5;r++){ x.fillStyle=r%2?'#22d3ee':'#4ade80';
        x.globalAlpha=active?.95:.45;
        x.fillRect(mx+6,my+6+r*7,18+((seed+r*7)%26),3); }
      x.globalAlpha=1;
    }
    x.fillStyle='#1c1742'; x.fillRect(mx+26,my+40,8,8);
  });
  /* keyboard + nameplate */
  rr2(x,cx-34,topY+6,68,10,3); x.fillStyle='#171040'; x.fill();
  x.strokeStyle='#4c2f9e'; x.stroke();
  rr2(x,cx-(big?92:66),topY+34,big?184:132,20,5);
  x.fillStyle='#0a0626'; x.fill();
  x.strokeStyle=meta.color; x.lineWidth=1.4; x.stroke();
  x.fillStyle=meta.color; x.font='bold '+(big?14:12)+'px system-ui';
  x.textAlign='center';
  x.fillText((big?'👑 ':'')+meta.desk,cx,topY+48); x.textAlign='left';
}
function drawRobot(x,cx,cy,meta,st,frame,seed,big){
  const s=big?1.22:1, walking=st.state==='walking_to_desk'||
    st.state==='returning'||st.state==='handoff';
  const bob=walking?Math.abs(Math.sin(frame*.55+seed))*4
    :Math.sin(frame*.14+seed)*1.4;
  const y=cy-bob;
  x.save(); x.translate(cx,y); x.scale(s,s);
  /* legs / feet */
  const swing=walking?Math.sin(frame*.55+seed)*8:0;
  x.strokeStyle='#2a2170'; x.lineWidth=6; x.lineCap='round';
  x.beginPath(); x.moveTo(-7,16); x.lineTo(-7+swing,30); x.stroke();
  x.beginPath(); x.moveTo(7,16); x.lineTo(7-swing,30); x.stroke();
  x.fillStyle=meta.color;
  x.fillRect(-13+swing,29,12,5); x.fillRect(1-swing,29,12,5);
  /* body */
  rr2(x,-16,-8,32,28,9); x.fillStyle=meta.shirt; x.fill();
  x.strokeStyle=meta.color; x.lineWidth=2; x.stroke();
  x.fillStyle='#0a0626'; rr2(x,-8,0,16,11,3); x.fill();
  x.fillStyle=meta.color; x.font='bold 8px monospace';
  x.textAlign='center'; x.fillText(meta.short,0,9); x.textAlign='left';
  /* arms: typing while working, swinging while walking */
  const type=st.state==='working'||st.state==='handoff';
  const a1=type?Math.sin(frame*1.5+seed)*4:swing*.7;
  const a2=type?Math.cos(frame*1.5+seed)*4:-swing*.7;
  x.strokeStyle=meta.shirt; x.lineWidth=6;
  x.beginPath(); x.moveTo(-15,-2); x.lineTo(-24,10+a1); x.stroke();
  x.beginPath(); x.moveTo(15,-2); x.lineTo(24,10+a2); x.stroke();
  x.fillStyle=meta.skin;
  x.beginPath(); x.arc(-24,11+a1,4,0,7); x.fill();
  x.beginPath(); x.arc(24,11+a2,4,0,7); x.fill();
  /* head: robot with headset */
  rr2(x,-17,-42,34,32,10); x.fillStyle='#e8ecff'; x.fill();
  x.strokeStyle=meta.color; x.lineWidth=2.4; x.stroke();
  rr2(x,-13,-36,26,18,7); x.fillStyle='#0b0826'; x.fill();
  const blink=((frame+seed*13)%46)>42;
  x.fillStyle=meta.color; x.shadowColor=meta.color; x.shadowBlur=7;
  if(blink){ x.fillRect(-9,-27,6,2); x.fillRect(3,-27,6,2); }
  else{ x.beginPath(); x.arc(-6,-26,3,0,7); x.fill();
        x.beginPath(); x.arc(6,-26,3,0,7); x.fill(); }
  x.shadowBlur=0;
  x.strokeStyle=st.stance==='CAUTION'?'#ef4444':'#4ade80';
  x.lineWidth=2; x.beginPath();
  if(st.stance==='CAUTION'){ x.moveTo(-5,-15); x.lineTo(5,-15); }
  else x.arc(0,-19,6,.25,Math.PI-.25);
  x.stroke();
  /* antenna + headset band, ear cups, mic */
  x.strokeStyle=meta.color; x.lineWidth=2.4;
  x.beginPath(); x.moveTo(0,-42); x.lineTo(0,-52); x.stroke();
  x.fillStyle=meta.color; x.shadowColor=meta.color; x.shadowBlur=9;
  x.beginPath(); x.arc(0,-55,4,0,7); x.fill(); x.shadowBlur=0;
  x.strokeStyle='#1f2937'; x.lineWidth=5;
  x.beginPath(); x.arc(0,-27,20,Math.PI*1.08,Math.PI*1.92); x.stroke();
  x.fillStyle='#111827';
  rr2(x,-23,-31,7,13,3); x.fill(); rr2(x,16,-31,7,13,3); x.fill();
  x.strokeStyle='#111827'; x.lineWidth=3;
  x.beginPath(); x.moveTo(19,-18); x.quadraticCurveTo(17,-10,9,-11);
  x.stroke();
  x.fillStyle=meta.color; x.beginPath(); x.arc(8,-11,3,0,7); x.fill();
  if(big){ /* supervisor crown */
    poly(x,[[-14,-52],[-14,-64],[-6,-56],[0,-68],[6,-56],[14,-64],
            [14,-52]],'#facc15');
    x.fillStyle='#ec4899'; x.beginPath(); x.arc(0,-57,3,0,7); x.fill();
  }
  x.restore();
  /* status pill */
  if(st.state!=='idle'){
    const label=st.statusLabel, w=label.length*7.4+18;
    const py=cy-(big?96:82)-bob;
    rr2(x,cx-w/2,py,w,19,9);
    x.fillStyle=st.stance==='CAUTION'?'rgba(127,29,29,.92)'
      :st.stance==='SUPPORTS'?'rgba(20,83,45,.92)'
      :'rgba(10,6,38,.92)'; x.fill();
    x.strokeStyle=meta.color; x.lineWidth=1.4; x.stroke();
    x.fillStyle='#fff'; x.font='bold 10.5px system-ui';
    x.textAlign='center'; x.fillText(label,cx,py+13.5);
    x.textAlign='left';
  }
}
const ease=t=>{ t=Math.max(0,Math.min(1,t)); return t*t*(3-2*t); };
function avatarPos(i,st,states,names){
  const home=HOME_POS[i], desk=DESK_POS[i];
  if(st.state==='idle') return home;
  if(st.state==='working') return desk;
  if(st.state==='walking_to_desk'){ const p=ease(st.progress);
    return {x:home.x+(desk.x-home.x)*p,
            y:home.y+(desk.y-home.y)*p-Math.sin(p*Math.PI)*16}; }
  if(st.state==='returning'){ const p=ease(st.progress);
    return {x:desk.x+(home.x-desk.x)*p,
            y:desk.y+(home.y-desk.y)*p-Math.sin(p*Math.PI)*16}; }
  if(st.state==='handoff'){
    const j=names.indexOf(st.to);
    if(j<0) return desk;
    const p=Math.sin(ease(st.progress)*Math.PI)*.2;
    return {x:desk.x+(DESK_POS[j].x-desk.x)*p,
            y:desk.y+(DESK_POS[j].y-desk.y)*p-6};
  }
  return home;
}
function drawOffice(){
  const cv=$('office'); if(!cv) return;
  const x=cv.getContext('2d'), W=960, H=540;
  if(cv.width!==W){ cv.width=W; cv.height=H; }
  const f=OFFICE.frame, names=agentNames();
  const reduced=window.matchMedia&&
    window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  let states=deriveAgentStates(STATE.events||[], officeNow());
  if(reduced) names.forEach(n=>{ states[n]={state:'working',
    statusLabel:DERIVE_ROLE_LABEL[n]||'WORKING',stance:null,
    progress:1,to:null}; });
  /* back wall + side glow */
  const wall=x.createLinearGradient(0,0,0,240);
  wall.addColorStop(0,'#241562'); wall.addColorStop(1,'#170f45');
  x.fillStyle=wall; x.fillRect(0,0,W,240);
  x.fillStyle='#eef0ff'; x.font='bold 17px system-ui';
  x.textAlign='center';
  x.shadowColor='#8b5cf6'; x.shadowBlur=14;
  x.fillText('✦ AI TRADING OFFICE ✦'+(SNAPSHOT?'  ·  SNAPSHOT REPLAY':''),
             W/2,24);
  x.shadowBlur=0; x.textAlign='left';
  drawWallChart(x,36,36,420,184,'BTCUSDT','BTC/USDT','#f7931a');
  drawWallChart(x,504,36,420,184,'XAUUSD','XAU/USD','#eab308');
  /* floor: perspective neon grid */
  const floor=x.createLinearGradient(0,240,0,H);
  floor.addColorStop(0,'#1d1450'); floor.addColorStop(1,'#0d0930');
  poly(x,[[0,240],[W,240],[W,H],[0,H]],floor);
  x.strokeStyle='rgba(59,130,246,.34)'; x.lineWidth=1.4;
  for(let i=-6;i<=14;i++){ x.beginPath();
    x.moveTo(W/2+(i-4)*62,240); x.lineTo(W/2+(i-4)*128,H); x.stroke(); }
  for(let i=0;i<7;i++){ const y=240+Math.pow(i/6,1.5)*300;
    x.strokeStyle='rgba(139,92,246,'+(.18+i*.06)+')';
    x.beginPath(); x.moveTo(0,y); x.lineTo(W,y); x.stroke(); }
  glowLine(x,0,240,W,240,'#22d3ee',.9,3);
  /* lounge: sofa + rug + lamp (left) */
  x.fillStyle='rgba(236,72,153,.14)';
  x.beginPath(); x.ellipse(84,428,76,112,0,0,7); x.fill();
  rr2(x,16,300,52,222,16); x.fillStyle='#3b2d7a'; x.fill();
  x.strokeStyle='#8b5cf6'; x.lineWidth=2; x.stroke();
  for(let i=0;i<4;i++){ rr2(x,24,312+i*52,36,42,10);
    x.fillStyle=i%2?'#4c3a9e':'#5b4aa3'; x.fill(); }
  x.fillStyle='#f472b6'; x.font='bold 12px system-ui';
  x.save(); x.translate(14,428); x.rotate(-Math.PI/2);
  x.textAlign='center'; x.fillText('LOUNGE',0,0); x.restore();
  glowLine(x,150,286,150,330,'#facc15',.8,3);
  x.fillStyle='#facc15'; x.shadowColor='#facc15'; x.shadowBlur=16;
  x.beginPath(); x.arc(150,282,8,0,7); x.fill(); x.shadowBlur=0;
  /* server rack (right) + plants */
  rr2(x,888,252,56,150,8); x.fillStyle='#0a0626'; x.fill();
  x.strokeStyle='#22d3ee'; x.lineWidth=2; x.stroke();
  for(let i=0;i<7;i++){ rr2(x,896,264+i*19,40,13,3);
    x.fillStyle='#1c1742'; x.fill();
    x.fillStyle=((f+i)%3)?'#22c55e':'#14532d';
    x.beginPath(); x.arc(928,270+i*19,3,0,7); x.fill(); }
  x.fillStyle='#67e8f9'; x.font='bold 10px system-ui';
  x.fillText('SERVER',892,246);
  [[176,262],[862,262]].forEach(([pxx,pyy])=>{
    poly(x,[[pxx-13,pyy+26],[pxx+13,pyy+26],[pxx+9,pyy+46],
            [pxx-9,pyy+46]],'#7c4a2d');
    x.strokeStyle='#22c55e'; x.lineWidth=4; x.lineCap='round';
    for(let i=-2;i<=2;i++){ x.beginPath(); x.moveTo(pxx,pyy+26);
      x.quadraticCurveTo(pxx+i*9,pyy+8,pxx+i*13,pyy-8-Math.abs(i)*-3);
      x.stroke(); } });
  /* glow links: working desks -> supervisor */
  const sup=DESK_POS[6];
  names.forEach((n,i)=>{ if(i===6) return;
    const st=states[n];
    if(st && (st.state==='working'||st.state==='handoff'))
      glowLine(x,DESK_POS[i].x,DESK_POS[i].y-40,sup.x,sup.y-58,
        AGENT_META[i].color,.30+.18*Math.sin(f*.3+i),2); });
  /* desks first (back rows), then avatars sorted by y */
  const order=[0,1,2,3,4,5,6];
  order.forEach(i=>{
    const st=states[names[i]]||{state:'idle'};
    drawDesk(x,DESK_POS[i].x,DESK_POS[i].y,AGENT_META[i],i===6,
      st.state==='working'||st.state==='handoff',
      i%2?'XAUUSD':'BTCUSDT',i*3);
  });
  const drawn=names.map((n,i)=>{
    const st=states[n]||{state:'idle',statusLabel:'IDLE'};
    return {i,st,pos:avatarPos(i,st,states,names)};
  }).sort((a,b)=>a.pos.y-b.pos.y);
  drawn.forEach(({i,st,pos})=>{
    /* chair shadow */
    x.fillStyle='rgba(0,0,0,.35)';
    x.beginPath(); x.ellipse(pos.x,pos.y+36,i===6?34:27,8,0,0,7);
    x.fill();
    drawRobot(x,pos.x,pos.y,AGENT_META[i],st,f,i*2.3,i===6);
    if(st.state==='idle'||st.state==='returning'||
       st.state==='walking_to_desk'){
      x.fillStyle=AGENT_META[i].color; x.font='bold 10px system-ui';
      x.textAlign='center';
      x.fillText(AGENT_META[i].short,pos.x,pos.y+50);
      x.textAlign='left'; }
  });
  /* handoff envelope packets */
  names.forEach((n,i)=>{ const st=states[n];
    if(!st || st.state!=='handoff') return;
    const j=names.indexOf(st.to); if(j<0) return;
    const p=ease(st.progress);
    const ex=DESK_POS[i].x+(DESK_POS[j].x-DESK_POS[i].x)*p;
    const ey=DESK_POS[i].y-52+(DESK_POS[j].y-DESK_POS[i].y)*p
             -Math.sin(p*Math.PI)*46;
    glowLine(x,DESK_POS[i].x,DESK_POS[i].y-52,
             DESK_POS[j].x,DESK_POS[j].y-52,'#facc15',.55,2.4);
    x.save(); x.translate(ex,ey); x.rotate(Math.sin(p*Math.PI)*.25);
    x.shadowColor='#facc15'; x.shadowBlur=16;
    rr2(x,-15,-10,30,20,3); x.fillStyle='#fef3c7'; x.fill();
    x.shadowBlur=0; x.strokeStyle='#f59e0b'; x.lineWidth=2; x.stroke();
    x.beginPath(); x.moveTo(-15,-10); x.lineTo(0,3); x.lineTo(15,-10);
    x.stroke(); x.restore();
  });
}
function officeLoop(ts){
  const reduced=window.matchMedia&&
    window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  if(reduced){ drawOffice(); return; }
  if(!OFFICE.last || ts-OFFICE.last>=66){  /* ~15fps, i3-friendly */
    OFFICE.last=ts; OFFICE.frame++;
    drawOffice();
    if(OFFICE.frame%8===0)
      document.querySelectorAll('canvas.avatar').forEach((cv,i)=>{
        const rep=agentReport(agentNames()[i]);
        drawAvatar(cv,AGENT_META[i],rep?rep.stance:'WAITING',
                   OFFICE.frame); });
  }
  OFFICE.raf=requestAnimationFrame(officeLoop);
}
function agentsHtml(){
  const names=agentNames();
  const byName=STATE.agents_by_name||{};
  const latest={};
  Object.values(STATE.agents||{}).forEach(reps=>(reps||[]).forEach(r=>{
    if(r.agent) latest[r.agent]=r; }));
  const states=deriveAgentStates(STATE.events||[], officeNow());
  return `<div class="agents">`+names.map((n,i)=>{
    const r=latest[n]||byName[n]; const meta=AGENT_META[i]||AGENT_META[0];
    const live=states[n];
    const head=`<div class="ahead"><canvas class="avatar" data-agent="${i}"></canvas>
      <div><div class="role">${meta.short}</div>
      <div class="nm">${esc(n)}</div></div></div>
      <p><span class="badge l1">${esc(live?live.statusLabel:'IDLE')}</span></p>`;
    if(!r) return `<div class="agent" style="--ac:${meta.color}">${head}
      <p><span class="stance st-WAITING">WAITING</span></p>
      <div class="confbar"><i style="width:0%"></i></div>
      <p class="muted">L2/L3 setup ka intezaar hai — setup bante hi ye agent
      research context dega. Signal iske bina bhi turant jaata hai.</p></div>`;
    const conf=r.confidence==null?null:Math.round(r.confidence*100);
    const glow=(r.stance==='SUPPORTS'||r.stance==='CAUTION')?' glow':'';
    return `<div class="agent${glow}" style="--ac:${meta.color}">${head}
      <p><span class="stance st-${esc(r.stance||'NEUTRAL')}">${esc(r.stance||'NEUTRAL')}</span>
      ${conf==null?'':`<span class="muted"> evidence ${conf}%</span>`}</p>
      ${conf==null?'':`<div class="confbar"><i style="width:${conf}%;background:${meta.color}"></i></div>`}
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
let lastFullRender=0, lastSignature='';
function stateSignature(){
  const evs=STATE.events||[];
  const last=evs.length?evs[evs.length-1]:{};
  return [evs.length,last.id||last.ts||'',
    (STATE.active_signals||[]).length,
    (STATE.telegram_alerts||[]).length,
    JSON.stringify(STATE.task_queue||[])].join('|');
}
function render(){
  lastFullRender=Date.now(); lastSignature=stateSignature();
  const btc=botInfo('BTCUSDT'), gold=botInfo('XAUUSD');
  const risk=STATE.risk||{};
  $('feedpills').innerHTML =
    [['BTC',btc],['Gold',gold]].map(([n,b])=>
      `<span class="pill"><span class="dot ${statusDot(b.status,b.source)}"></span>${n}: ${esc(b.status)}</span>`).join('')
    + `<span class="pill">Risk: daily ${fmt(risk.daily_r)}R · losses ${esc(risk.consecutive_losses??0)}${risk.emergency_stop?' · EMERGENCY STOP':''}</span>`;
  $('kpistrip').innerHTML = kpiHtml();
  $('ticker').innerHTML = tickerHtml();
  $('taskqueue').innerHTML = taskQueueHtml();
  $('telegram').innerHTML = telegramHtml();
  $('activity').innerHTML = activityHtml();
  $('bots').innerHTML = botCard('BTCUSDT','BTC Bot','₿','#f7931a')
                      + botCard('XAUUSD','Gold Bot','🥇','#eab308');
  drawCandles($('chart-BTCUSDT'), btc.candles, '#f7931a');
  drawCandles($('chart-XAUUSD'), gold.candles, '#eab308');
  $('paperhud').innerHTML = paperHudHtml();
  $('signals').innerHTML = signalsHtml();
  $('agents').innerHTML = agentsHtml();
  document.querySelectorAll('canvas.avatar').forEach((cv,i)=>{
    const rep=agentReport(agentNames()[i]);
    drawAvatar(cv,AGENT_META[i],rep?rep.stance:'WAITING',OFFICE.frame); });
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
  $('backtest').innerHTML = backtestHtml();
  $('settings').innerHTML = settingsHtml();
  $('updated').textContent = 'Data updated: ' +
    ist(STATE.generated_at || new Date().toISOString()) +
    (SNAPSHOT ? ' · SNAPSHOT page hai, auto-refresh band hai'
              : ' · har 4 second mein poll, sections 15 second par refresh');
}
async function refresh(){
  if(SNAPSHOT) return;
  try{ const r=await fetch('/api/state',{cache:'no-store'});
    if(!r.ok) return;
    STATE=await r.json();
    /* office + KPI react to every poll; heavy sections throttled,
       unless new events/signals arrived */
    $('kpistrip').innerHTML=kpiHtml();
    if(stateSignature()!==lastSignature ||
       Date.now()-lastFullRender>=FULL_RENDER_MS) render();
  }catch(e){}
}
setupReplay();
render();
requestAnimationFrame(officeLoop);
if(!SNAPSHOT) setInterval(refresh,POLL_MS);
let resizeTimer=0;
window.addEventListener('resize',()=>{
  clearTimeout(resizeTimer); resizeTimer=setTimeout(render,250); });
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
    """JSON-safe dashboard state (signals/agents/candles/events)."""
    payload = _jsonable(state or {})
    payload.setdefault("agent_names", AGENT_NAMES)
    payload.setdefault("alert_only", True)
    payload.setdefault("version", "V3")
    payload.setdefault("events", [])
    payload.setdefault("task_queue", [])
    payload.setdefault("telegram_alerts", [])
    config = payload.get("config_summary")
    payload["config_summary"] = (
        {k: config[k] for k in _CONFIG_KEYS if k in config}
        if isinstance(config, dict) else {})
    return payload


def render_dashboard(state: dict, *, snapshot: bool = False) -> str:
    payload = state_payload(state)
    initial = json.dumps(payload, default=str).replace("</", "<\\/")
    snap_banner = (
        '<div class="banner snap">SNAPSHOT — ye page ek samay ka '
        'status dikhata hai, live nahi hai. Office mein latest events '
        'ka replay chalega, phir sab settle ho jaayega. Asli live '
        'dashboard laptop par START.bat chalane se khulta hai. Gold '
        'data synthetic hai jab tak MT5 na jude.</div>' if snapshot else "")
    return f"""<!DOCTYPE html>
<html lang="hi">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>AI Trading Desk V3 — Pixel Office Dashboard</title>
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
<section class="kpistrip" id="kpistrip" aria-label="Key indicators"></section>
<div class="ticker" id="ticker" aria-label="Price ticker"></div>
<div class="officegrid">
<section class="office-card" id="office-sec"><h2>🏢 PIXEL TRADING OFFICE —
NEON AI OFFICE V3
<span class="muted">(wall charts BTC + Gold asli state candles dikhate
hain; avatars backend events par lounge se desk jaate hain, handoff
envelope udta hai — neeche Live Activity feed iska saboot hai)</span></h2>
<canvas id="office" width="960" height="540"
aria-label="Neon isometric trading office with seven robot agents"></canvas>
</section>
<div class="sidecol">
<section class="card" id="tasks-sec"><h2>🗂️ Task Queue</h2>
<div id="taskqueue"></div></section>
<section class="card" id="telegram-sec"><h2>✈️ Telegram Alerts</h2>
<div id="telegram"></div></section>
<section class="card" id="activity-sec"><h2>⚡ Live Activity</h2>
<div id="activity"></div></section>
</div>
</div>
<section class="grid2" id="charts-sec">
<div id="bots" style="display:contents"></div></section>
<section class="card" id="signals-sec"><h2>📡 Active Signals — L1 / L2 / L3</h2>
<div id="signals"></div></section>
<section class="card" id="agents-sec"><h2>🧠 AI Research Team — 7 Agents</h2>
<div id="agents"></div></section>
<section class="card" id="paper-sec"><h2>📝 Paper Trading (simulated)</h2>
<div id="paper"></div></section>
<section class="paperhud" id="paperhud"></section>
<section class="grid2" id="data-sec">
  <div class="card"><h2>🕘 Signal History (SQLite)</h2>
  <div id="history"></div></div>
  <div class="card"><h2>🩺 Feed Health Log</h2>
  <div id="feedlog"></div></div>
</section>
<section class="card"><h2>⚙️ Strategies</h2><div id="strategies"></div></section>
<section class="card" id="backtest-sec"><h2>🧪 Backtest</h2>
<div id="backtest"></div></section>
<section class="card" id="settings-sec"><h2>🔧 Settings (read-only)</h2>
<div id="settings"></div></section>
<footer><span id="updated"></span><br>
Data labels hamesha sach bolte hain: BTC spot-mirror matlab futures nahi,
SYNTHETIC matlab asli Gold data nahi, broker tick volume order flow nahi
hota. Backtest/paper numbers future profit ka vaada kabhi nahi hote.</footer>
</div>
<nav class="bottomnav" aria-label="Dashboard sections">
<a href="#office-sec">🏢 Office</a><a href="#charts-sec">📈 Charts</a>
<a href="#signals-sec">📡 Signals</a><a href="#tasks-sec">🗂️ Tasks</a>
<a href="#data-sec">🗄️ Data</a><a href="#backtest-sec">🧪 Backtest</a>
<a href="#settings-sec">🔧 Settings</a></nav>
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
                        "version": state.get("version", "V3"),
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
    print(f"Dashboard on http://{host}:{port} (alert-only V3, /api/state)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nDashboard stopped.")
    finally:
        server.server_close()
