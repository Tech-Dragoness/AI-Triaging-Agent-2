"""
data_loader.py — Load and enrich claim rows with user history and
minimum evidence requirements.
"""

from pathlib import Path

import pandas as pd

from utils import logger


# ---------------------------------------------------------------------------
# Issue-family lookup — maps claim conversation keywords → evidence req family
# ---------------------------------------------------------------------------
ISSUE_FAMILY_MAP = {
    # Car
    "dent": "dent or scratch",
    "scratch": "dent or scratch",
    "bumper": "dent or scratch",
    "panel": "dent or scratch",
    "crack": "crack, broken, or missing part",
    "shatter": "crack, broken, or missing part",
    "broken": "crack, broken, or missing part",
    "missing": "crack, broken, or missing part",
    "glass": "crack, broken, or missing part",
    "windshield": "crack, broken, or missing part",
    "mirror": "crack, broken, or missing part",
    "headlight": "crack, broken, or missing part",
    "taillight": "crack, broken, or missing part",
    # Laptop
    "screen": "screen, keyboard, or trackpad",
    "keyboard": "screen, keyboard, or trackpad",
    "trackpad": "screen, keyboard, or trackpad",
    "hinge": "hinge, lid, corner, body, or port",
    "lid": "hinge, lid, corner, body, or port",
    "corner": "hinge, lid, corner, body, or port",
    "port": "hinge, lid, corner, body, or port",
    # Package
    "torn": "crushed, torn, or seal damage",
    "crushed": "crushed, torn, or seal damage",
    "seal": "crushed, torn, or seal damage",
    "stain": "water, stain, or label damage",
    "water": "water, stain, or label damage",
    "label": "water, stain, or label damage",
    "contents": "contents or inner item",
    "item": "contents or inner item",
}


def _infer_issue_family(user_claim: str) -> str:
    """Best-effort: scan the claim conversation for known keywords."""
    lower = user_claim.lower()
    for kw, family in ISSUE_FAMILY_MAP.items():
        if kw in lower:
            return family
    return "general claim review"


class DataLoader:
    """Loads all datasets and provides per-row enrichment."""

    def __init__(self, dataset_dir: str = "dataset") -> None:
        base = Path(dataset_dir)

        self.user_history: pd.DataFrame = pd.read_csv(
            base / "user_history.csv", dtype=str
        ).fillna("")
        self.user_history.set_index("user_id", inplace=True)

        self.evidence_reqs: pd.DataFrame = pd.read_csv(
            base / "evidence_requirements.csv", dtype=str
        ).fillna("")

        logger.info(
            "DataLoader ready: %d users, %d evidence rules.",
            len(self.user_history),
            len(self.evidence_reqs),
        )

    # ------------------------------------------------------------------
    def get_user_history_text(self, user_id: str) -> str:
        """Return a formatted text block for the given user's history."""
        if user_id not in self.user_history.index:
            return "No user history found."
        row = self.user_history.loc[user_id]
        return (
            f"Past claims: {row.get('past_claim_count', 'N/A')} | "
            f"Accepted: {row.get('accept_claim', 'N/A')} | "
            f"Manual review: {row.get('manual_review_claim', 'N/A')} | "
            f"Rejected: {row.get('rejected_claim', 'N/A')} | "
            f"Last 90 days: {row.get('last_90_days_claim_count', 'N/A')} | "
            f"Flags: {row.get('history_flags', 'none')} | "
            f"Summary: {row.get('history_summary', 'N/A')}"
        )

    def get_evidence_requirements_text(
        self, claim_object: str, user_claim: str
    ) -> str:
        """
        Return relevant evidence requirement lines for this claim object and
        inferred issue family, plus the universal 'all' requirements.
        """
        issue_family = _infer_issue_family(user_claim)
        obj = claim_object.lower()

        # Pull rows that match: (claim_object OR 'all') AND applies_to matches
        mask = (
            (self.evidence_reqs["claim_object"].isin([obj, "all"]))
        )
        relevant = self.evidence_reqs[mask]

        if relevant.empty:
            return "No specific evidence requirements found."

        lines = []
        for _, r in relevant.iterrows():
            lines.append(
                f"[{r['requirement_id']}] applies_to={r['applies_to']}: "
                f"{r['minimum_image_evidence']}"
            )
        return "\n".join(lines)

    # ------------------------------------------------------------------
    def load_claims(self, csv_path: str) -> pd.DataFrame:
        """Load a claims CSV and return a DataFrame."""
        df = pd.read_csv(csv_path, dtype=str).fillna("")
        logger.info("Loaded %d claims from %s", len(df), csv_path)
        return df
