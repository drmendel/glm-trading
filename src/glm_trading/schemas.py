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

FUNDAMENTAL_SCHEMA = {
    "type": "object",
    "properties": {
        "ticker": {"type": "string"},
        "decision_date": {"type": "string", "pattern": r"^\d{4}-\d{2}-\d{2}$"},
        "event_type": {
            "type": "string",
            "enum": ["operating_results", "guidance", "capital_return", "financing", "m_and_a", "legal_regulatory", "accounting", "management", "other"],
        },
        "assessment": {"type": "string", "enum": ["YES", "NO", "UNCERTAIN", "NOT_RELEVANT"]},
        "confidence": {"type": "number", "minimum": 0, "maximum": 1},
        "evidence_ids": {"type": "array", "items": {"type": "string"}},
        "rationale": {"type": "string"},
    },
    "required": ["ticker", "decision_date", "event_type", "assessment", "confidence", "evidence_ids", "rationale"],
    "additionalProperties": False,
}
