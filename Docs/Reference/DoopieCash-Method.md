# DoopieCash "Traden doe je zo!" — Method Reference & Encodable Rules

External trading-method reference distilled from the book **_Traden doe je zo!_** (DoopieCash — Chris Janssens & Berry Vrolijk, ISBN 9789083364902). Captured as candidate input for the PolyScalper / Hyperliquid **exit-engine** and **risk-agent** work.

> **This is reference material, not an authoritative PolyScalper spec.** The bot's own strategy specs are `Docs/Strategy_Specs/STRAT-*`. Nothing here overrides SPEC-/STRAT-/DOC- documents. Adopt, adapt, or ignore per the implementer's judgement.

## Provenance & confidence

| Marker | Source | Confidence |
|---|---|---|
| **[verbatim]** | Photographed book pages: full TOC + Ch 4 (Risk, pp.67–77) + Ch 9 (Scalpen, pp.131–148) + Ch 11 (Positie management, pp.165–173) | High — direct from the text |
| **[toc]** | Section exists in the TOC but body text not yet photographed (Ch 12 pillars, Ch 13–16 psychology) | Medium — title + method-consistent inference |
| **[derived]** | Our mapping to the bot; not in the book | Engineering judgement |

Core method = **APA** (_Abrupte Prijs Actie_ / Abrupt Price Action): price-action trading on the 3-min chart, exploiting the tendency of abrupt moves to be retested.

---

## 0. TL;DR — the encodable core

| Knob | Scalp | Daytrade | Swing |
|---|---|---|---|
| **Primary timeframe** | 3-min (context 4h→15m→3m→1m) | 15-min | HTF (4h/1D) |
| **Risk per trade** | 1% standard · 0.5–0.25% learning | 1% | ≤ 2% |
| **Stop distance** | fixed **0.25%** | **1%** (the "1·1·2" rule) | structure-based |
| **TP1 / TP2** | +0.25% / +0.50% | +1% / +2% | 1:2.5–1:3, runners beyond |
| **Default split** | 40/40/20 | 40/40/20 or 30/30/40 | 5×20 / 30/30/40 (TP3/TP4 runners) |
| **Stop after TP1** | → entry (risk-free) | → entry | → entry |
| **RR floor / target** | ≥ 1:2 / ≥ 1:3 | ~1:2 | 1:2.5–1:3+ |

**Three rules that carry most of the edge:**
1. **Size the position to the stop, never the reverse:** `size = (capital × risk%) ÷ stop_distance`.
2. **Stop at the "Level 2" structural point** (one step beyond the obvious local level), not a fixed %/$ and not where the crowd parks.
3. **Scale out across multiple TPs and ratchet the stop up behind each fill** (`SL→entry→TP1→TP2…`). They do **not** auto-trail.

---

## 1. The method

**Philosophy (Ch 4 opener):** _"Don't focus on making money, focus on protecting what you have"_ (Paul Tudor Jones). **Minimizing loss > maximizing gain** — _"als je je verlies leert te beperken dan komt de winst vanzelf."_ Consistent profitability is framed as a **1.5–2 year** endeavour ("geen sprint maar een marathon").

**Difficulty ladder:** swing (anyone can learn) → daytrade (harder) → **scalp (hardest)**. Learn swing first; the *mechanics are identical across styles* (setup, risk, price action) — only the timeframe, noise, and speed change.

**The three styles** are the top-level switch that sets risk-%, RR expectation, and management intensity. The lower the timeframe, the more **active** the position management.

---

## 2. Risk model  *(Ch 4 — [verbatim])*

Risk management has **five components**: ① risico per trade · ② risk/reward · ③ de stop loss · ④ trade risico (quality) · ⑤ winstneming (profit-taking).

### 2.1 Risk per trade

The % of capital risked per trade. The point is survival of losing streaks (a 50%-WR system still throws 6–7 losers in a row).

**Drawdown survival — $10k start, 15 consecutive losers (Fig 35):**

| Risk/trade | Capital remaining |
|---|---|
| 1% | ~$8,800 |
| 2% | ~$7,500 |
| 5% | < $5,000 |
| 10% | ~$2,000 |

**Risk-% by style:**
- **Swing ≤ 2%** ("never more than 2%, often less").
- **Daytrade 1%** (standard).
- **Scalp:** Ch 9 states their *standard* is **1%** (same as daytrade), dialled to **0.5% / 0.25% while learning**; Ch 4 frames scalp conservatively at **"0.5% or less."** Beginners (any style): **0.25–0.5%**.
- ⚠️ *Tension to resolve when encoding:* treat **1% as the experienced-scalp default, 0.5–0.25% as the learning/derisked default.* The "0.25%" quoted in the Ch 9 scalp section is the **stop distance**, not the account risk.

### 2.2 Position sizing — the foundational rule

> Risk is about **money**, not position size. Small position + wide stop = same risk as big position + tight stop.

```
risk_$        = capital × risk_pct
units         = risk_$ ÷ stop_distance_per_unit
position_size = units × entry_price
```

**Worked example [verbatim]:** $10,000 account, 2% → $200 max risk. AMZN entry $110, stop $80 → $30 risk/share → `$200 / $30 = 6.6 shares` → position size `6.6 × $110 = $726`.

### 2.3 Risk / Reward (RR)

Expressed **1:X** — TP sits X× the stop distance. RR is a **decision tool** ("you don't know where price goes; RR is how you judge if the trade is worth it"), not a guarantee.

**A negative RR can still be profitable at a high win rate [verbatim]:** WR 70%, RR 1:0.9, risk $10 / reward $9, 100 trades → winners `70×$9=$630`, losers `30×$10=$300`, net **+$330 → +$3.30/trade**.

**Targets by style:** scalp ≥1:3 (strive), ~1:2 floor; daytrade ~1:2; **swing 1:2.5–1:3 with TP3/TP4 runners that push realized RR higher.** Finetune RR easiest on swing → day → scalp.

### 2.4 Trade quality gate (trade risico)

You don't have to take every trade. Mediocre trades — entered before the setup confirms, or with no setup (emotion, tips, chasing a spike, boredom) — slowly eat the account even *with* stops. **Define the conditions under which you'll enter the market, and hold to them.** _"Beter geen trade dan een slechte trade."_

---

## 3. Stop-loss model  *(Ch 4 + 9 + 11 — [verbatim])*

### 3.1 Principle
The stop is the **invalidation price** — where the technical premise no longer holds, *"the point where you no longer want to be in the trade."* Always set in advance ("je verzekering"). **Place the stop first at a logical level, then size to it** — never a fixed %/$ from current price.

### 3.2 The "Level 2 stop" rule  *(load-bearing — repeated in Ch 4, 9, 11)*
> Never place the stop at the obvious nearest level ("**Level 1**") where the crowd parks. **Zoom out to prior price action and place it at the next structural level just beyond ("Level 2").** A good stop is also a price you'd consider an *entry*. The wick that hunts Level-1 stops won't reach Level 2.

**Corollary:** a *smaller position with the stop in the right place* beats a *bigger position with the stop in the wrong place*.

### 3.3 The stop-ratchet state machine  *(the key encodable behaviour)*
They **manually ratchet** the stop behind each filled TP — they explicitly **reject auto-trailing stops** because "a trailing stop ignores price action; it just follows at a fixed %."

```
state INITIAL : stop = Level-2 structural stop
on TP1 fill  → stop = ENTRY            # trade is now risk-free
on TP2 fill  → stop = TP1              # (optional; or leave it to give the runner room)
on TPn fill  → stop = TP(n-1)
```
You needn't move it at *every* TP, but never moving it risks a largely-winning trade closing red — so **lock in at least part of the profit after a TP**. Leaving the stop after TP2 (to give the runner room) is a per-trade judgement call, favoured when price action is volatile but conviction is high.

### 3.4 Default stop distances
- **Daytrade — the "1·1·2 regel":** SL 1%, TP1 1%, TP2 2% from entry. Explicit **beginner training wheels** ("zwemband") — graduate to price-action-based stops.
- **Scalp — fixed 0.25%:** tested extensively; 0.15% was too tight; 0.25% is "still tight, and it should be — if 0.25% breaks, the trade wasn't good enough."

### 3.5 Slippage
No fill is guaranteed at the exact stop in volatile tape (price can gap through). Mitigation: **reduce position size in high-volatility conditions.**

---

## 4. Take-profit model  *(Ch 9 + 11 — [verbatim])*

### 4.1 Principle
**Always scale out** — never close the whole position at one target. Take a partial (½, ⅓, or a tranche), keep the rest, and **move the stop up on every partial to lock the gain.** Take profit **on plan, never on feeling** (on feeling you keep pushing the TP out and never bank it). **Arm the trade with entry + stop + TP all preset** — predefining the TP is as important as predefining the stop.

### 4.2 TPSplitPolicy — the three schemes

| Policy | Tranches (TP1 / TP2 / runner) | Character | Use when |
|---|---|---|---|
| **5×20** | 20·20·20·20·**20** (5 exits) | Maximize the ride; last 20% ~never sold | Strong trend that may run long; **re-feed on pullbacks** while HH/HL holds |
| **30/30/40** | 30 · 30 · **40** | Big runner | Good chance of a *longer* trend |
| **40/40/20** | 40 · 40 · **20** | Bank 80% fast | **Quick counter-trend** move you want out of ("surf the wave, exit fast") |

- **They mainly use 40/40/20 or 30/30/40.** Variants exist (45/45/10 for a fast exit, even 80/10/10 for a monster) — *the exact split matters less than pre-planning scenarios so you can match the split to the trade.*
- **Always leave TP1 in place.** Don't habitually adjust TPs (emotion takes over); only shift if the situation genuinely changes.
- The last tranche (the **"loper" / runner**) is kept open in case the move is the start of a trend reversal — that optionality is where outsized RR comes from.

### 4.3 TP distances
- **Scalp:** TP1 +0.25% (1R), TP2 +0.50% (2R). Runner beyond.
- **Daytrade:** TP1 +1%, TP2 +2% (the 1·1·2 rule), or placed at the 5-levels structure.
- **Swing:** at HTF structure; TP3/TP4 deliberately far so realized RR > planned.
- *Always anchor TPs to price-action structure; the percentages are defaults to finetune via the order journal.*

---

## 5. Entry model  *(Ch 11 — [verbatim])*

### 5.1 The "5 levels" — your positional map (per daytrade)
A price map drawn **before** trading; entry, stop, and TPs all live on these lines:
1. **Daily-range high**
2. **Daily-range low**  (1 & 2 drawn on the 15-min)
3. **Midpoint = the "no-trade zone"** — don't open trades around it
4. **+ 5.** Two interesting levels either side (4h levels, intraday levels, or un-retested abrupt moves)

### 5.2 Entry placement
- **Longs enter *below* the no-trade zone; shorts *above* it** — as close to a range line as possible for best odds.
- **Frontrun vs backrun** — tune to your own failure mode:
  - keep *just missing* entries → **frontrun** (sit slightly early/inside the line)
  - keep getting *stopped by a hair* → **backrun** (sit slightly late/beyond the line)
- **Phased entry** (to start small): e.g. 30% at entry-line 1, 30% between lines, 40% at entry-line 2.

---

## 6. Scalp setups — the APA pattern library  *(Ch 9 — [verbatim])*

**The "void" (their "backtest" jargon):** an abrupt move leaves an **untested empty zone / gap**; price tends to **return to retest it**. All three setups trade that return. (≈ fair-value-gap / imbalance.)

**Timeframe workflow:** always **zoom out first** — 4h structure → 15-min → **3-min (trade)** → 1-min (sharpest). "Constructies binnen constructies": know the larger structure before trading the small one. Arm with **limit orders**; keep **separate accounts per style**.

| Setup | Pattern | Entry |
|---|---|---|
| **De V-Vorm** | Sharp reversal printing a clean V (inverted V for shorts) | **At the point of the V** — the snap-back |
| **De Abrupte ontsnapping** | Price escapes a range on **high volume** (cleaner = better) | On the **rejection/retest of the level where the escape began** |
| **De Onderbreking** | A smooth move **stutters** mid-way with a brief counter-pullback | At the **point of the (inverted) V** where it pauses |

**V-Vorm confirmation checklist** (take only the best — "the raisins from the porridge"):
1. **Sharp V** (sharper angle = better)
2. **A void** / clear retest zone
3. **Trend alignment** — for a long: larger uptrend, or the V broke out of a bigger structure
4. **≥ 3 candles in the impulse direction** out of the V (green for longs, red for shorts) — proof of "enough power"
5. **Level confluence** on higher timeframes

**Management lesson from their worked examples:** even a trade that reverses after TP1 can close **green** because the partial was banked and the stop ratcheted to entry. And the cautionary one: a forced entry on an unclear V *against* the local trend = the overtrading trap.

---

## 7. The three styles compared

| | **Swing (Ch 7)** | **Daytrade (Ch 8)** | **Scalp (Ch 9)** |
|---|---|---|---|
| Hold | days–weeks | minutes–hours (flat EOD) | seconds–<15 min |
| Chart | HTF, "set & forget" | 15-min, "de dagstart" | 3-min, APA |
| Risk/trade | ≤2% | 1% | 1% (0.5–0.25% learning) |
| Stop | structure | 1% (1·1·2) | fixed 0.25% |
| RR | 1:2.5–1:3+ | ~1:2 | ≥1:3 strive / 1:2 floor |
| Mgmt | passive | active | very active |
| Key risk | overnight gaps | leverage | speed / slippage |

---

## 8. System evaluation — the 4 pillars  *(Ch 12 — [toc])*

Evaluate the **order journal** (separate journal per style) on exactly four numbers, finetuning one at a time over a sufficient sample:
1. **Risico per trade** · 2. **Win rate** · 3. **Risk/Reward** · 4. **Aantal trades** (sample size — don't tune on noise).
> "Het perfecte systeem" doesn't exist — you optimize the four, you don't solve them. (Conceptually a human Meta-Learner: fixed feature set, windowed evaluation, bounded adjustment.)

---

## 9. Trading psychology — the DoopieCash "Big Ten"  *(Ch 16 — [toc])*

Several are directly encodable as guardrails (flagged →):
1. Trading is a marathon, not a sprint
2. Begin klein (start small)
3. Trade op basis van de prijsactie
4. Met je ego verdien je geen geld  → no averaging-down into a loser
5. **Hoop is geen strategie**  → never widen/cancel a stop
6. Word niet verliefd op een trade  → no position attachment
7. De beste trade voelt vaak het slechtst aan
8. Goedkoop en duur bestaat niet — only levels
9. Trade niet uit verveling  → no-signal ⇒ no-trade
10. Je kunt niet leren traden zonder fouten te maken

---

## 10. Mapping to PolyScalper / HL bot  *([derived] — candidate shapes, not prescriptions)*

| Book concept | Bot surface | Note |
|---|---|---|
| **TPSplitPolicy** (5×20 / 30·30·40 / 40·40·20) | Exit-engine TP plan (built on the targets wired in `1175ba9`) | A finite, **regime-selected** enum. Strong-trend regime → 5×20/30·30·40; chop/counter-trend → 40·40·20 |
| **Stop-ratchet SM** (`SL→entry→TP1→TP2`) | Exit-engine stop state machine (`118bfd0` breakeven-vs-protective) | Generalize the breakeven move to **N rungs**, one per TP fill |
| **Level-2 stop** (structural, one step beyond) | HL stop placement | The book's answer to "tight k=1.5 stops get wicked out" ([[project_hl_stop_regime_bug_cluster]]) — anchor to the *next* structural level, not just an ATR floor |
| **No auto-trailing** (manual ratchet to structure) | `ChandelierTrail` plan | The book would **ratchet to structure**, not trail by fixed ATR distance — weigh against the planned trailing fix |
| **Stop-derived sizing** `size=risk÷stop_dist` | HL sizing path | **Audit:** confirm sizing keys off *stop distance*, not a fixed notional |
| **Risk-% by style** | Regime-keyed risk config | swing ≤2% / day 1% / scalp 1% (0.5–0.25% derisked) |
| **No-trade zone + "beter geen trade…"** | Risk-agent pre-trade veto | A mid-range band where signals are suppressed |
| **4 pillars** | Meta-Learner | Fixed feature set, windowed eval, bounded delta — already the shape of `learning_*` |

**Open questions to resolve before encoding:**
- Reconcile scalp risk-% (1% vs ≤0.5%) into one regime default.
- Decide whether the runner ratchets to structure (book) or trails by ATR (current plan) — they conflict.
- "Level 2" needs a concrete structural definition in code (swing pivot? prior session level? volume node?).

---

## Appendix A — full book table of contents

```
Deel I — De Basis
  1 Ons verhaal (Chris, Berry, Vincent, Mike)
  2 De basis van het traden (TA zin/onzin, steun/weerstand, trend, 7 do's & don'ts)
  3 Hoe werkt technische analyse (candles, timeframes, prijsactie, golfbeweging,
    constructies, levels, liquiditeit, momentum, compressie, driehoeken,
    volume profile, fixed-range VP, VWAP)
  4 Risk management (risico/trade, RR, stop loss, trade risico, winstneming)   ← captured
  5 Je trading plan
  6 Trading tools (hardware, charting, brokers/exchanges)
Deel II — De Praktijk
  7 Swingtraden (analyse, RR, set & forget, overnight risico, 6 voorbeelden)
  8 Daytraden (dagstart, constructies, leverage, risk mgmt, 3 voorbeelden)
  9 Scalpen (APA: abrupte prijsactie, V-Vorm, abrupte ontsnapping,             ← captured
    onderbreking; stop/TP/positiegrootte; 3 voorbeelden)
  10 Backtesten (gradaties/confirmaties, trend, VWAP, volume profile)
  11 Positie management (5 levels, entry/stop/TP mgmt, 5×20·30/30/40·40/40/20,  ← captured
     stappenplan)
  12 Systeem evaluatie (orderdagboek, de 4 pilaren, finetunen)
Deel III — De Psychologie
  13 Mind management (succes, leercurve, mindset, stress)
  14 De kracht van een trading community
  15 Hoe word je een winnende trader (beginperiode, opschalen, shortcuts)
  16 Rondetafelgesprek + de DoopieCash Big Ten
  Begrippenlijst · Meer informatie
```

## Appendix B — glossary (their jargon)

| Term | Meaning |
|---|---|
| **APA** | Abrupte Prijs Actie — the in-house price-action method (3-min) |
| **Void** / their **"backtest"** | Untested empty zone left by an abrupt move; price tends to return to it (≈ FVG/imbalance) |
| **No-trade zone** | Midpoint of the daily range; don't open trades around it |
| **Level 1 / Level 2 stop** | Level 1 = obvious local stop (crowd); Level 2 = next structural level just beyond (preferred) |
| **Loper / runner** | The final TP tranche kept open to ride an extended move |
| **Frontrun / backrun** | Enter slightly before / after the entry line, per your miss-vs-stopout tendency |
| **1·1·2 regel** | Daytrade beginner default: SL 1%, TP1 1%, TP2 2% |
