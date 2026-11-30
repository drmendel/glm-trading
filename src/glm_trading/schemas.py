"""JSON schemas the LLM stages must satisfy (also enforced locally with jsonschema)."""

FACT_CATEGORIES = [
    "results",
    "guidance",
    "production",
    "prices_realized",
    "capital_spending",
    "debt_and_liquidity",
    "shareholder_returns",
    "acquisitions_divestitures",
    "management_governance",
    "legal_regulatory",
    "other",
]

EVIDENCE_SCHEMA = {
    "type": "object",
    "properties": {
        "ticker": {"type": "string"},
        "filing_id": {"type": "string"},
        "summary": {"type": "string"},
        "facts": {
            "type": "array",
            "maxItems": 8,
            "items": {
                "type": "object",
                "properties": {
                    "id": {"type": "string", "pattern": "^F[1-8]$"},
                    "statement": {"type": "string"},
                    "category": {"type": "string", "enum": FACT_CATEGORIES},
                    "direction": {"type": "string", "enum": ["positive", "negative", "neutral"]},
                    "quote": {"type": "string"},
                },
                "required": ["id", "statement", "category", "direction", "quote"],
                "additionalProperties": False,
            },
        },
    },
    "required": ["ticker", "filing_id", "summary", "facts"],
    "additionalProperties": False,
}

DECISIONS = ["BUY", "SELL", "HOLD", "NO_TRADE"]

DECISION_SCHEMA = {
    "type": "object",
    "properties": {
        "ticker": {"type": "string"},
        "decision_date": {"type": "string", "pattern": r"^\d{4}-\d{2}-\d{2}$"},
        "decision": {"type": "string", "enum": DECISIONS},
        "confidence": {"type": "number", "minimum": 0, "maximum": 1},
        "evidence_ids": {"type": "array", "items": {"type": "string"}, "minItems": 1},
        "rationale": {"type": "string"},
        "risks": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["ticker", "decision_date", "decision", "confidence", "evidence_ids", "rationale", "risks"],
    "additionalProperties": False,
}
