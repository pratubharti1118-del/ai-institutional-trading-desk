# Third-party notices / license audit (2026-12-20)

Ye project clean-room apni implementation hai; kisi repo ka code vendor
nahi kiya gaya. Sirf architecture ideas liye gaye hain:

- TradingAgents (TauricResearch/TradingAgents) — Apache License 2.0.
  Idea: multi-agent research team. Hamare 7 agents apne rule-based
  modules hain (trading_desk/agents.py).
- Paperclip (paperclipai/paperclip) — MIT License.
  Idea: agent management/coordination. Shuru me istemal nahi; apna
  chhota Master Controller + ResearchTeam kaafi hai.
- OpenBB (openbq-org/OpenBB) — Apache License 2.0.
  Idea: data platform. Live order flow ke liye direct Binance/Bybit/
  Exness MT5 feeds istemal hote hain; OpenBB optional research data
  ke liye baad me joda ja sakta hai.

V3 dashboard/office concept attribution (clean-room): agent-office
visual concept in GitHub projects se inspired hai —
harishkotra/agent-office (MIT), AgentSystemLabs/agent-office (MIT),
vitormenoli/agent-office-3d (MIT), W17ant/Claude-Office (MIT).
Inme se kisi ka code, asset ya text vendor/copy nahi kiya gaya;
event system, dashboard aur pixel art apni implementation hain.

Project kisi ek repository par nirbhar nahi hai. Python standard
library only (Gold MT5 ke liye optional MetaTrader5 package, sirf
Windows laptop par). Data providers/LLM APIs ki apni terms aur cost
alag se lagegi; default setup zero-budget hai.
