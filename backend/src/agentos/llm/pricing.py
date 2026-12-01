"""USD per million tokens, first-party Claude API rates (cached 2026-11-03 from the claude-api
skill). Re-check before trusting cost budgets; update here only. Haiku 5.5 prices apply to
prompts up to 100K tokens ($0.50 / $2.50 beyond), so budgets for long prompts are optimistic.
"""

from agentos.llm.base import Pricing

PRICING: dict[str, Pricing] = {
    "claude-opus-5-5": Pricing(input_per_mtok=4.0, output_per_mtok=20.0),
    "claude-sonnet-5-5": Pricing(input_per_mtok=2.0, output_per_mtok=10.0),
    "claude-haiku-5-5": Pricing(input_per_mtok=0.10, output_per_mtok=0.50),
    # OpenRouter free router: $0 per token, so cost caps never trigger; step and token caps
    # still bound a run. Free endpoints may log prompts: send only non-sensitive data.
    "openrouter/free": Pricing(input_per_mtok=0.0, output_per_mtok=0.0),
}
