# Timestamped quote-to-model comparison

The quote snapshot adapter connects the canonical `MarketQuote` contract to
the bookmaker overround and model-edge calculations.

It accepts one exact snapshot only: fixture, source, bookmaker, market,
settlement period, line, quote phase, and quoted timestamp must match across
all outcomes. Duplicate selections and in-play quotes are rejected. The model
distribution must contain exactly the same canonical outcome keys.

The caller must supply a complete mutually-exclusive outcome set and verify
provider provenance. The adapter cannot infer missing outcomes, prove the
quote was publicly available or executable, or establish that the source's
timestamp is authentic.

Proportional normalization is a transparent baseline de-vig method, not a
claim that the resulting probabilities are the true market probabilities.
Expected net return is defined only for standard win/loss settlement. Pushes,
voids, dead heats, half wins/losses, and Asian quarter-lines require dedicated
settlement-aware calculations and are not supported by this adapter.
