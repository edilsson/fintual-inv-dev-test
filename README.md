# Portfolio Optimization Service

A REST service that estimates an optimal long-only portfolio from a CSV of daily returns.

- **Live URL:** https://fintual-inv-dev-test.onrender.com (opens the interactive docs, where you can try the endpoint from the browser)
- **Production architecture (Pregunta 2):** see [ARCHITECTURE.md](ARCHITECTURE.md)

```bash
curl -X POST https://fintual-inv-dev-test.onrender.com/optimize-portfolio \
  -H "Content-Type: multipart/form-data" \
  -F "file=@returns.csv" \
  -F "risk_level=0.15" \
  -F "max_weight=0.15"
```

```json
{
  "optimal_portfolio": {
    "SPY US Equity": 0.15,
    "FTEC US Equity": 0.113982,
    "KOMP US Equity": 0.0,
    "QQQM US Equity": 0.15,
    "SOXX US Equity": 0.0,
    "FLCH US Equity": 0.0,
    "VUG US Equity": 0.15,
    "IAUM US Equity": 0.15,
    "FLIN US Equity": 0.15,
    "XLY US Equity": 0.109693,
    "BIL US Equity": 0.026325,
    "CEMB US Equity": 0.0
  }
}
```

The response follows the required format exactly: every ticker in the file, weights ≥ 0 that sum to exactly 1, rounded to 6 decimals.

---

## Optimization method and why I chose it

### What it solves

**Markowitz mean-variance with robust estimation.** Find the weights `w` that

```
maximize    μᵀw                      (expected annual return)
subject to  √(wᵀΣw) ≤ risk_level     (annualized volatility ceiling)
            0 ≤ wᵢ ≤ max_weight      (long-only, per-asset cap)
            Σ wᵢ = 1                 (fully invested)
```

- **`risk_level` = maximum annualized volatility**, in decimals (`0.15` = 15%). Volatility is the most widely understood risk measure: a client reads it as "how much this portfolio typically swings in a year."
- **Optimality = highest expected return within the client's risk budget.** This maps directly onto the API: the client says how much risk they accept, and the service maximizes return within it.
- The problem is convex (a second-order cone program). It is solved exactly with [cvxpy](https://www.cvxpy.org/) and the Clarabel solver in a few milliseconds, with the same answer every time.

### Why this method, given this data

The sample file covers about **500 trading days (~2 years)**. With that much history, the biggest danger in real use is **estimation error, not the choice of model**:

1. **Expected returns are the noisiest input.** Two years of data can't reliably separate a 10% asset from a 20% one. Plain Markowitz trusts these numbers fully and piles into whatever happened to perform best recently, which gives unstable, concentrated portfolios.
2. **Volatilities and correlations are estimated much more reliably,** because every day of data informs them.
3. **Tail measures such as 95% CVaR rest on only ~25 observations** (the worst 5% of days). In theory CVaR suits crash risk better. With this little data, its estimate is itself unstable.

So the method constrains the input that is well estimated (volatility) and makes the noisy inputs more robust:

| Technique | What it fixes |
|---|---|
| **Ledoit-Wolf shrinkage of correlations** | Sample correlations are noisy and can make the covariance ill-conditioned. Ledoit-Wolf shrinks them toward zero, which keeps the matrix well-conditioned and positive definite. Each asset's volatility is kept as observed: textbook Ledoit-Wolf pulls all variances toward the average and made T-bills look ~3× riskier than they are (caught with the [example files](#example-files)). |
| **Expected-return shrinkage** (50% toward the cross-asset mean) | Reduces how much the noisiest input is trusted. Assets keep their ranking but the gaps between them narrow, so the optimizer stops over-betting on recent winners. Configurable via `PORTOPT_MEAN_SHRINKAGE`. |
| **`max_weight` cap** | Forces diversification. It is also one of the most effective practical guards against estimation error. |

**Alternatives considered:**
- **Mean-CVaR (Rockafellar-Uryasev):** implemented as an optional strategy, `risk_measure=cvar` (see below). Not the default, for the sample-size reason above.
- **Black-Litterman:** needs market-cap weights and explicit investor views, and neither is part of the input.
- **Minimum variance / risk parity:** robust because they ignore expected returns, but they don't use `risk_level` as a budget, and the API asks for an optimum under a maximum risk.

### Results on the sample `returns.csv` (`max_weight = 0.15`)

| risk_level | Volatility | Expected return* | Main holdings |
|---|---|---|---|
| 0.10 | 10.0% | 16.8% | Growth, Nasdaq, gold, India, EM bonds, T-bills (15% each) + S&P |
| 0.12 | 12.0% | 18.1% | Mix of equities, gold and T-bills |
| 0.15 | 15.0% | 19.8% | Mostly equities + gold |
| 0.18 | 18.0% | 20.8% | Tech and growth equities + gold |
| 1.00 | 19.6% | 21.2% | Constraint non-binding: highest-return assets at the 15% cap |

\* Shrunk historical estimates for 2023–2025, a strong period for US tech. They describe the past and are not a forecast.

Note the risk behavior. As the budget tightens, the optimizer moves into gold, bonds and T-bills, which are lower-volatility assets that move independently of equities. With a 15% cap, **the minimum achievable volatility is ~9.3%.** A lower request returns a clear error that states this number. The PDF's example `risk_level=1.0` (100% volatility) is effectively unconstrained, so the result is the highest-return portfolio the caps allow.

### Optional: `risk_measure=cvar`

Send `risk_measure=cvar` to use **mean-CVaR** instead. `risk_level` is then the maximum **daily 95% historical CVaR**: the average loss on the worst 5% of days (`0.02` = 2%). It is solved as a linear program with the Rockafellar-Uryasev formulation. Both methods implement the same `PortfolioOptimizer` interface ([app/optimization/base.py](app/optimization/base.py)), so a new method is one class plus one registry entry.

---

## API

`POST /optimize-portfolio` (`multipart/form-data`)

| Field | Type | Required | Description |
|---|---|---|---|
| `file` | CSV | yes | First column = dates; one column per ticker (header = ticker); daily simple returns as decimals (`0.01` = 1%). |
| `risk_level` | float | yes | Max risk: annualized volatility (default) or daily 95% CVaR (`cvar`). |
| `max_weight` | float | yes | Max weight per asset, in `(0, 1]`. Must satisfy `max_weight × n_assets ≥ 1`. |
| `risk_measure` | string | no | `volatility` (default) or `cvar`. |

**Errors** use one envelope: `{"error": {"code", "message", "details", "request_id"}}`.

| Status | `code` | When |
|---|---|---|
| 422 | `invalid_returns_file` | Not a CSV, bad dates, non-numeric values, values in percent, too many gaps, constant series, too few rows (< 60) or file too large (> 5 MB) |
| 422 | `invalid_parameters` | Out-of-range parameters, or `max_weight` too small to invest 100% (the response includes `min_feasible_max_weight`) |
| 422 | `infeasible` | `risk_level` below the minimum achievable (the response includes `min_achievable_risk`) |
| 422 | `invalid_request` | Missing or wrongly typed fields |
| 500 | `optimization_failed` | Solver failure or a result that fails the invariant checks. A bad portfolio is never returned as a success. |

Also available: `GET /health`, `GET /docs` (OpenAPI).

### Data handling assumptions
- Rows with no values at all are dropped (the sample's first row has no prior price). An isolated gap is treated as a 0% return. A ticker with more than 5% gaps is rejected rather than guessed.
- Returns are simple daily returns, annualized with 252 trading days.
- Long-only, fully invested, no transaction costs and no current holdings (the problem is solved from scratch).

---

## Production-minded details

What the code already does to be ready for production use. The surrounding infrastructure (gateway, queue, database, monitoring) is the proposal in [ARCHITECTURE.md](ARCHITECTURE.md).

- **Layered design:** HTTP ([app/main.py](app/main.py)) → orchestration ([app/services/portfolio.py](app/services/portfolio.py)) → parsing ([app/data/parser.py](app/data/parser.py)), estimation ([app/optimization/estimators.py](app/optimization/estimators.py)) and strategies ([app/optimization/](app/optimization/)).
- **Invariant checks after every solve:** weights sum to 1, respect `[0, max_weight]` and stay within the risk budget. Otherwise the request fails loudly.
- **Deterministic:** fixed solvers and no randomness, so the same input always gives the same output (needed for audits and for reproducing incidents).
- **Traceability:** structured JSON logs (readable as-is by Cloud Logging, CloudWatch or Render) record each run's parameters, achieved risk, expected return and `model_version`. They are tied to an `X-Request-ID` that is echoed back or generated. The response body stays exactly as specified.
- **Stateless:** scales horizontally by adding instances. The CPU-bound solve runs off the event loop.
- **Bounded inputs:** limits on file size, rows and tickers protect a public endpoint.
- **Configurable through env vars** (`PORTOPT_*`, see [app/core/config.py](app/core/config.py)).
- **CI:** lint, type-check, tests and image build on every push and PR ([.github/workflows/ci.yml](.github/workflows/ci.yml)).

## Running locally

```bash
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -c constraints.txt -e ".[dev]"
uvicorn app.main:app --reload --port 8080           # http://localhost:8080/docs
pytest -q && ruff check app tests && mypy app
```

With Docker:
```bash
docker build -t portfolio-optimizer .
docker run -p 8080:8080 portfolio-optimizer
```

## Example files

[examples/](examples/) contains synthetic return files built so the right answer is known in advance. Each series is rescaled so its historical mean and volatility match the targets exactly (regenerate with `python scripts/generate_examples.py`).

| File | Assets | What a correct result looks like |
|---|---|---|
| `risk_ladder.csv` | CASH (4% return / 0.5% vol), BONDS (5% / 6%), STOCKS (10% / 18%), TECH (15% / 30%) | `risk_level=0.005` → ~100% CASH; the mix moves through bonds and stocks as the budget grows; `0.40` → 100% TECH (with `max_weight=1`). |
| `diversification.csv` | A and B nearly identical (10% / 20%, correlation 0.95); C independent (8% / 20%) | At `risk_level=0.15` the optimizer buys ~30% of C despite its lower return, because it reduces risk; at `0.20` it holds only A and B. The minimum achievable is 14.04%, matching the hand calculation. |
| `large_universe.csv` | 50 assets, 3 years | Responds in well under a second; weights sum to 1 and respect `max_weight`. |
| `percent_returns.csv` | Same as `risk_ladder`, written as percentages | Rejected with `invalid_returns_file`: "Values look like percentages". |

```bash
curl -X POST http://localhost:8080/optimize-portfolio \
  -F "file=@examples/risk_ladder.csv" -F "risk_level=0.005" -F "max_weight=1"
```

## Deployment

The test deployment runs on **[Render](https://render.com)** as a Docker web service built from this repository's [Dockerfile](Dockerfile). Render redeploys automatically on every push to `main`. Configuration: health check path `/health`; no environment variables required.

Because the service is a standard stateless container listening on `$PORT`, it runs unchanged on any container platform. The production proposal (managed containers on the team's cloud, plus a gateway, async jobs and an audit database) is described in [ARCHITECTURE.md](ARCHITECTURE.md).

## Project layout

```
app/
  main.py                 FastAPI app, error handling, request IDs
  api/schemas.py          Response and error models
  core/                   Settings, domain errors, JSON logging
  data/parser.py          CSV parsing and validation
  optimization/
    estimators.py         Shrunk expected returns, covariance with shrunk correlations
    base.py               PortfolioOptimizer interface and shared solver helpers
    mean_variance.py      Default strategy (volatility ceiling)
    cvar.py               Optional strategy (CVaR ceiling)
  services/portfolio.py   Orchestration, weight post-processing, invariant checks
tests/                    Parser, optimizer properties and API tests (49)
examples/                 Synthetic return files with known expected behavior
scripts/                  Example file generator
```

## How I used AI

I built this project with Claude Code (Anthropic's coding agent) as a pair programmer. It wrote most of the code, tests and documentation. I directed the work, made the decisions and checked the results.

- **Learning the domain.** I don't come from finance. Before choosing a method, I asked for the basics (expected return, volatility, VaR/CVaR, Markowitz). I also questioned the first recommendation: was it chosen because it was easier to explain, or because it fit this data better? The answer, that estimation error dominates with ~2 years of data, became the rationale in this README.
- **Decisions.** Volatility as the default risk measure with CVaR as an option; removing an extra `metadata` field so the response matches the spec exactly; deploying the test version on Render instead of Cloud Run, on a paid plan so reviewers don't hit cold starts; keeping what is deployed clearly separate from the production proposal.
- **Verification.** I didn't take the output on trust. Every change went through the test suite, a local Docker run and the same requests against the live URL. I also asked for synthetic example files with known answers. They exposed a real flaw in the first version (textbook Ledoit-Wolf made T-bills look ~3× riskier than they are), which was then fixed (see [Example files](#example-files)).
- **Question 2.** [ARCHITECTURE.md](ARCHITECTURE.md) was drafted with AI. I reviewed it and went through the parts I didn't know, but I'm not an architecture expert. My answer in the application form is written in my own words and sticks to what I understand.
