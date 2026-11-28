# Airport Investment Intelligence Agent - Design

## 1. What it does

A chat agent that helps analysts at a US airport-modernization investment firm find airports where **terminal expansion** would pay off, because more flights and passengers want to use them than the airport can comfortably serve. It answers questions like the four in the brief, ranks and compares airports with a **deterministic score**, explains every number, and supports follow-up questions (typed or spoken, in any language).

```
 Streamlit chat  --HTTP-->  FastAPI  -->  Agent loop (Claude)  -->  7 tools  -->  Scoring engine  -->  Data snapshot
 (frontend/)                routes.py      agent.py                  tools.py      scoring.py          data_store.py
                                                                        |                                   |
                                                                        +--> live public APIs <-------------+-- public APIs
```

**The core rule: the LLM never produces a number.** Every number in an answer comes from a tool that runs plain Python on public data. The LLM understands the question, chooses the tools, asks clarifying questions when needed, and explains the result.

## 2. Data

| Source | Access | Used for | Refresh |
|---|---|---|---|
| BTS T-100, summary by origin airport | **Socrata API** (`data.bts.gov`, JSON) | Monthly passengers, seats, departures per airport (2018 to latest) | Snapshot, 30 days; also queried **live** by a tool |
| BTS T-100 Segment, all carriers | TranStats download (ZIP) | Route level: distance, aircraft type (passenger/freight) | Snapshot, 30 days |
| BTS Airline Delay Causes | TranStats download (ZIP) | Delays by cause per airport and month (NAS, weather, carrier...) | Snapshot, 30 days |
| FAA commercial service enplanements | Excel on faa.gov | Airport list and hub size (Large / Medium / Small) | Snapshot, 30 days |
| FAA NAS Status | **Live API** (XML) | Ground stops and delays right now (context only) | Every question |
| OurAirports | Public CSV | Location, runways, FAA-to-IATA code mapping | Snapshot, 30 days |
| OpenStreetMap | Nominatim + **Overpass API** | Number of gates per airport | Snapshot, 90 days |

**Coverage:** the 144 airports the FAA classifies as Large (30), Medium (35) or Small (79) hubs, including Puerto Rico, Guam and the US Virgin Islands. Smaller "non-hub" airports (about 380 more) are excluded: the investments are small and their growth percentages are noisy (an airport going from 10,000 to 20,000 passengers "grew 100%").

**Snapshot plus live calls.** Scoring needs every airport's data at once and must be reproducible, so the data is downloaded into a local snapshot (CSV files with source and date in `metadata.json`) and refreshed automatically when it is older than its allowed age. If a refresh fails, the old file is used and marked stale. Two tools also call public APIs at question time (current FAA status, latest BTS months), clearly labeled as live and never used in a score.

**Data problems found and fixed:** the FAA and BTS use different codes for some airports (Mesa Gateway is IWA at the FAA and AZA at BTS), Palm Beach changed its code from PBI to DJT, and US territories were initially missed. The OpenStreetMap main API rate-limited bulk downloads, so gate counts use the read-only Overpass API with small count queries in batches.

## 3. Scoring methodology

### 3.1 Metrics (last 12 months of data, compared with the same 12 months two years earlier)

| Metric | Calculation | Why |
|---|---|---|
| Growth % | (passengers now / two years ago)^0.5 - 1 | How fast the existing terminal is filling up |
| Passengers added | passengers now - two years ago | How much revenue is at stake |
| Gate load | (passengers / gates) / median of airports of the same hub size | Is the terminal already full? Compared with same-size airports because large airports naturally use each gate more |
| Load factor | passengers / seats | Full planes mean demand is waiting |
| NAS delay rate | flights delayed by the National Aviation System / all flights | Runway and airspace congestion |

Passenger counts are **departing** passengers (enplanements). Airports and news usually report total passengers, about twice as many; the agent always says which one it uses.

**Not in the score, shown as context only:** growth vs 2019 (mostly measures the COVID recovery), total size (already reflected in "passengers added"; adding it would count size twice), all-cause delays and cancellations (mostly airline and weather problems, not the airport).
**Dropped:** departures per runway (misleading: it ranks SFO as not congested, because its four runways are close together and cannot work in parallel) and the seats-vs-passengers growth gap (99% correlated with the change in load factor).

### 3.2 From metrics to scores

1. **Each metric becomes 0-100 = the share of covered airports it beats.** Easy to explain ("PWM beats 75% of airports on growth") and robust to outliers (an extreme value gets 100 and does not stretch the scale for everyone else).
2. **Terminal score** = 20% growth % + 20% passengers added + 40% gate load + 20% load factor. Gate load and growth carry the most weight because they say the terminal is full, or will be. Load factor carries less because it partly reflects airline business models (low-cost carriers fill their planes on purpose).
3. **Opportunity score** = terminal score, reduced when runways are clearly congested: no reduction until NAS delays reach 1.5x the typical airport, rising to 30% at 3x. A bigger terminal adds little value if airlines cannot add flights. This reduction affects 15 airports (SFO, SAN, BOS, LGA, EWR, ORD, DCA...), the ones known for congestion.
4. **Main bottleneck and recommendation** per airport:

| Terminal score >= 60 | Runways congested (NAS >= 1.5x typical) | Main bottleneck | Recommendation |
|---|---|---|---|
| yes | no | terminal | **strong candidate** |
| yes | yes | both | partial case: runways limit the benefit |
| no | yes | runways | not a terminal case |
| no | no | none | no clear case today |

A ranking always has a top 10, so the agent calls an airport a strong candidate only from this recommendation, not from its position.

5. **Warnings and completeness.** Airports with very busy gates but slow growth get a warning that growth may be held back by full gates (e.g. AUS, SNA). If an input is missing, its weight is spread over the others and **data completeness** (share of the five inputs available) drops. This measures availability, not accuracy.

**Worked example, SFO:** growth 3.19%/yr beats 69.9% of airports, +1,611,741 passengers beats 99.3%, gate load 1.04x beats 57.2%, load factor 81.65% beats 86.7%. Terminal score = 0.2x69.9 + 0.2x99.3 + 0.4x57.2 + 0.2x86.7 = **74.1**. NAS delays are 19.7% (3.86x typical), so the reduction is the full 30%: opportunity score = **51.9**, main bottleneck "both".

### 3.3 Question-specific calculations

- **Long-haul share (Q3):** departing passenger flights of at least 3,000 miles (about 6 hours), cargo excluded. Reported both as a share of flights and of passengers, because many short flights on small planes make them very different. Anchorage: 2.8% of flights, 6.1% of passengers. The threshold can be changed in the question.
- **Unmet demand (Q4):** a 0-100 index (average of three signs: full planes, congested runways, crowded gates, strongest sign first for the "why") plus an estimate: the seats needed to bring load factor down to a normal level (between the typical airport's 78.4% and 80%), converted to flights. SFO: index 81, about 0.67-1.35 million seats or 3,900-7,900 flights a year, driven mainly by the runways. It only counts people who already fly, so real unmet demand is probably higher.

## 4. Where and how AI is used

| Done by the LLM (Claude Opus 5.5) | Done by code (deterministic) |
|---|---|
| Understanding the question, in any language | Downloading and cleaning data |
| Choosing which tools to call and with which filters | All metrics, scores, rankings, bottlenecks, estimates |
| Asking a clarifying question when ambiguity would change the answer | The sources panel and score table in the UI |
| Remembering the conversation for follow-ups | Speech-to-text (Whisper, run locally) |
| Explaining the result in plain words | |

- **Tools (7):** `find_airports`, `rank_airports`, `get_airport_details`, `long_haul_share`, `unmet_demand`, `live_airport_status`, `live_monthly_traffic`. Each is a thin wrapper around the scoring engine or a public API, and returns the sources it used.
- **Instructions (`system_prompt.md`):** numbers only from tools; state the data period and every assumption ("LA" read as LAX, offering Burbank, Long Beach and Ontario); ask a clarifying question only when the ambiguity changes the answer, otherwise answer with a stated default; mark general knowledge as such ("general knowledge, not from the data"); explain scope. The method description in the instructions is generated from `config.py`, so the explanation always matches the code.
- **Agent loop:** about 40 lines on the official Anthropic SDK: send the conversation and tool list, run the tools Claude asks for, send the results back, repeat until it answers (safety limit of 10 rounds). Instructions and tools are prompt-cached. If the model declines a request, the API retries on a fallback model.
- **The sources panel is built by code** from the tools that actually ran, not written by the LLM, so it is always accurate.
- **Voice input:** the chat box has a microphone; the recording is transcribed by an open-source Whisper model running locally on the server (no API key, nothing sent to another service, Hebrew and other languages supported), then handled like a typed question. Answers in right-to-left languages are displayed right to left.

## 5. Scope and assumptions

- **The ranking measures the opportunity for terminal expansion.** Runway capacity is measured and used as a constraint and a bottleneck label, but runway investments are not ranked: their feasibility depends on land, environmental approval and public funding, and there is no public data for those here.
- **Backward-looking by design:** scores come from what was measured in the last two years. Capital programs already planned, land, regulation (e.g. limits at DCA) and airline strategy are not in the data. The score is a first filter; an analyst should check those next.
- **Gate counts** come from OpenStreetMap and are within about 10% of official figures where we could check (SNA and PWM exact, SFO and LAX close, BOS about 10% high). Five airports have no gates mapped and are scored without that input.
- **Delay data** covers the carriers that report to BTS; HVN has none. NAS delays also include non-extreme weather such as fog.

## 6. Key tradeoffs

| Decision | Chosen | Alternative | Why |
|---|---|---|---|
| Score scale | Share of airports beaten (percentile) | Min-max or absolute thresholds | Explainable and robust to outliers; tested: switching methods barely changes the load factor results |
| Comparison group | One national ranking, gate load compared within hub size | Rank only within the same size | The firm's questions cross sizes (a New England list mixes BOS and PWM) |
| Growth | Last two years, % and passengers added, 50/50 | Vs 2019, or last year only | 2019 mostly measures COVID recovery; one year is noisy; % alone favors tiny airports, passengers alone ignores them |
| Runway congestion | Reduces the score (up to 30%) and labels the bottleneck | Warning only | The brief asks where renovation is most profitable; a terminal cannot add flights if runways are full |
| Penalty basis | Real delay rate vs the typical airport | Rank among airports | Rank-based reduction hit 71 airports, including ones barely above typical; rate-based hits the 15 really congested |
| Data access | Snapshot + live tools | Live calls only | Ranking needs all airports, answers must be reproducible, demos must not depend on an API being up |
| Agent framework | Own loop on the official SDK | Managed Agents, LangGraph | One agent with 7 fast local tools; 40 transparent lines are easier to explain and test. Managed Agents suits agents that need their own sandbox or long-running jobs; LangGraph suits multi-agent or human-in-the-loop flows |
| Gate data | OpenStreetMap | Commercial data (OAG, Cirium) | Free and public; accuracy checked and stated |
| Conversations | JSON files, no user accounts | Database with login | Enough for the brief; a real deployment would store them per user |
| Speech to text | Local Whisper | Cloud speech API | No extra key or cost, works offline, keeps recordings on the server |

## 7. How we know the answers are right

| Layer | Check | Result |
|---|---|---|
| Data | `tests/test_data_quality.py` on the real snapshot | Two independent BTS sources agree exactly for all 144 airports; FAA and BTS within 3.2%; no unknown gaps |
| Calculations | `tests/test_hand_calculation.py`: a second, independent implementation | Identical scores for 7 airports (SFO, BOS, PWM, HVN, LAX, SNA, ANC) |
| Stability | `sensitivity_analysis.py`: each weight +/-10 points, penalty variations | 8-10 of the top 10 unchanged in every variant; rank correlation >= 0.97; New England's top two never change |
| Agent | `evaluate_agent.py`: 10 questions incl. adversarial ones | See `docs/AGENT_EVALUATION.md`: tool choice, behavior checks, and every number in the answer looked up in the tool results |
| Code | 46 unit tests (`pytest`) | All pass |

We also compared the agent with two web-search assistants on "compare all large airports". The underlying traffic facts matched (e.g. year-on-year change: DFW -2.6% vs -2.5%, LAX -3.8% in both). The differences came from units (departing vs total passengers), scope (terminal-only vs any investment) and their use of forward-looking news (capital programs, land), which this agent deliberately does not use. The comparison led to four improvements: explicit departing-passenger labels, "data completeness" instead of "confidence", the per-airport recommendation, and the capped-growth warning.

## 8. Limitations and next steps

- Add forward-looking inputs: FAA Terminal Area Forecast, airport capital improvement plans, airport land area (FAA records) to flag airports that cannot expand.
- Add fares (BTS DB1B) as another unmet-demand signal: constrained airports often show high fares rather than fuller planes.
- Store conversations per user in a database, behind a login.
- Run the agent evaluation in CI on every change to the instructions or tools.
