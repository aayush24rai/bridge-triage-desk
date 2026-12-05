# Deterioration backtest (fit <= 2015, test 2016-2025)

**Accuracy line:** Fit on NBI history through 2015 only: predicted the next governing-rating drop within two years for 27% of the bridges that actually dropped in 2016-2025 (n=59; open-ended predictions count as misses); naive 'entry year + network median' baseline 44%. 80% band contained the outcome for 86% of 176 bridges.

- Within-2-yr hit rate by method: network_median 23% (n=52), own_trend 57% (n=7)
- Will-it-drop-by-2025 yes/no agreement 51% vs always-guess-majority 66%.
- P(drop within 2 yrs) from 2015: n=182, observed rate 11%, mean predicted 20%, Brier 0.154 vs base-rate Brier 0.098, AUC 0.57.
- P(drop within 5 yrs) from 2015: n=177, observed rate 18%, mean predicted 32%, Brier 0.229 vs base-rate Brier 0.144, AUC 0.52.
- Simpler yearly-hazard-by-rating model, P(drop within 2 yrs): n=182, observed 11%, mean predicted 12%, Brier 0.089 vs base-rate 0.098, AUC 0.63.
- Simpler yearly-hazard-by-rating model, P(drop within 5 yrs): n=177, observed 18%, mean predicted 27%, Brier 0.139 vs base-rate 0.144, AUC 0.64.
- Probability model used in outputs: yearly_hazard_by_rating (lower 5-yr Brier).

**Output mode:** `inspect_early_warning` (cost wording only if within-2-yr >= 50% and band coverage >= 70%).
