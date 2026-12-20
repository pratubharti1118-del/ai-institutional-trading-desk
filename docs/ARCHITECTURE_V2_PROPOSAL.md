# Architecture V2 Proposal — AI Research Layer (Pratiksha, 2026-12-20)

Reel idea ko copy nahi karna hai. Goal hedge-fund jaisi badi research team nahi,
balki BTC aur Gold ke chhote, tez, high-quality setups pehchanna hai.

## Teen open-source projects ki asal bhoomika
- TradingAgents (TauricResearch/TradingAgents) — research brain: technical,
  quantitative, macro, risk analysis, multiple agent opinions. Research
  assistant hai, khud trade execute nahi karta.
- Paperclip (paperclipai/paperclip) — agent manager: task assignment,
  monitoring, budget, coordination. Strategy engine nahi hai.
- OpenBB (openbq-org/OpenBB) — data platform: historical/macro/research data.
  Live order flow ke liye direct exchange/broker feeds phir bhi chahiye.

## Hamari architecture
1. Market Data — Binance + Bybit + Exness MT5 + historical data
2. Institutional Analysis — Liquidity, Footprint, Delta, CVD, Volume Profile
3. Strategy Bots — BTC Bot + Gold Bot, independent strategies,
   deterministic Entry/SL/TP/Invalidation (main engine)
4. AI Research Team — TradingAgents + custom Risk Analyst, sirf important
   setup par extra research
Master Controller (signal tracking, risk, duplicate filter) ->
Telegram + Trading Dashboard alerts.

## Sabse important niyam
AI har second behes nahi karega. Strategy engine setup pehchanta hai,
alert turant jaata hai; AI research baad mein context/risk deta hai.
LLM ki deri se entry signal kabhi nahi rukega. Isse latency aur API cost
dono kam rahenge.

## Faisle
- Paperclip shuru mein anivarya nahi; chhota Master Controller kaafi hai.
  Zaroorat badhne par baad mein jodenge.
- Open source ka matlab zero operating cost nahi: LLM API, data providers
  aur kuch market-data services par kharcha ho sakta hai.

## Roadmap
GitHub code/license audit -> component selection -> clean repository ->
BTC/Gold data infrastructure -> independent strategy engines -> historical
backtesting -> AI research agents -> Telegram alerts -> chart dashboard ->
live paper trading.

## Khula faisla: kitne AI agents?
- 3 — Technical, Order Flow, Risk
- 5 — Technical, Liquidity, Order Flow, Quantitative, Risk (pasandeeda)
- 7 — upar ke 5 + Macro Research + Strategy Supervisor
Agents har second decision nahi lenge; entry signals tez strategy engines
hi banayenge.

## Final decision (2026-12-20)
Pratiksha ne **7 Agents** chune: Technical, Liquidity, Order Flow,
Quantitative, Risk, Macro Research, Strategy Supervisor.
Agents sirf important setup par research/risk context denge; entry signal
deterministic strategy engine se turant jayega.

## License audit (2026-12-20, GitHub LICENSE files se verified)
- TradingAgents (TauricResearch/TradingAgents): Apache License 2.0
- Paperclip (paperclipai/paperclip): MIT License
- OpenBB (openbq-org/OpenBB): Apache License 2.0
Teeno permissive licenses hain: use/modify/distribute allowed hai, copyright
aur license notice rakhna zaroori hai. Data providers aur LLM APIs ki apni
terms/cost alag se lagegi.
