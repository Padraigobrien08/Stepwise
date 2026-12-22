"""What Claude calls cost, to keep the public demo inside its daily budget.

US dollars per million tokens (input, output), from Anthropic's price list,
checked 2026-12-22. Prompt caching isn't used, so cache prices aren't needed.
"""

PRICES = {
    "claude-haiku-4-5": (1.00, 5.00),
    "claude-haiku-5-5": (0.10, 0.50),   # prompts up to 100K tokens
    "claude-sonnet-5": (2.00, 10.00),
    "claude-sonnet-5-5": (2.00, 10.00),
    "claude-opus-5-5": (4.00, 20.00),
}

# An unknown model is priced like the most expensive one, so a missing entry
# makes the budget run out early rather than overspend.
_UNKNOWN = (10.00, 50.00)


def cost_usd(model: str, input_tokens: int, output_tokens: int) -> float:
    price_in, price_out = PRICES.get(model, _UNKNOWN)
    return (input_tokens * price_in + output_tokens * price_out) / 1_000_000
