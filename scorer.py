# ============================================================
# scorer.py — Lead quality scoring
#
# Scores each lead 0–100 based on signals that indicate:
#   - Likelihood to spend on ads
#   - Reachability (has email)
#   - Business maturity (running ads already)
#   - Fit with ICP
#
# Scored leads get a tier: A / B / C
# A-tier leads should be prioritized in outreach.
# ============================================================
from dataclasses import dataclass
from enrichment import Lead
from utils.logger import get_logger

logger = get_logger()


@dataclass
class ScoredLead:
    """Lead with quality score attached."""
    lead: Lead
    score: int = 0
    tier: str = "C"
    score_breakdown: dict = None

    def to_sheet_row(self) -> list:
        row = self.lead.to_sheet_row()
        row.extend([self.score, self.tier])
        return row

    @staticmethod
    def sheet_headers() -> list:
        return Lead.sheet_headers() + ["Quality Score", "Tier"]


class LeadScorer:
    """
    Scores leads on a 0–100 scale.

    Signal weights are tuned for digital marketing agency ICP:
    ecommerce brands in US/UAE/ME likely to buy paid media services.
    """

    WEIGHTS = {
        # Email presence — unreachable lead = 0 value
        "has_email":              25,

        # Already running ads = already spending = easier sell
        "has_meta_pixel":         15,
        "has_google_ads":         10,
        "has_tiktok_pixel":        5,
        "has_klaviyo":             5,   # email marketing = scaling mindset

        # Ecommerce signals = right audience
        "has_ecommerce_signals":  10,
        "has_checkout":            5,

        # Email capture = lead gen aware = growth focused
        "has_email_capture":       5,

        # Platform — Shopify brands spend more on marketing on average
        "platform_shopify":        8,
        "platform_bigcommerce":    4,
        "platform_woo":            2,

        # ICP confidence
        "icp_high_confidence":     6,
        "icp_medium_confidence":   3,

        # ICP type bonus — fashion/luxury = higher AOV = bigger ad budgets
        "icp_fashion":             3,
        "icp_luxury":              5,
        "icp_beauty":              2,
    }

    def score(self, lead: Lead) -> ScoredLead:
        breakdown = {}
        total = 0

        def add(key: str, condition: bool):
            if condition:
                pts = self.WEIGHTS.get(key, 0)
                breakdown[key] = pts
                return pts
            return 0

        total += add("has_email", bool(lead.email))
        total += add("has_meta_pixel", lead.has_meta_pixel)
        total += add("has_google_ads", lead.has_google_ads)
        total += add("has_tiktok_pixel", lead.has_tiktok_pixel)
        total += add("has_klaviyo", "Klaviyo" in lead.ad_pixels)
        total += add("has_ecommerce_signals", lead.has_ecommerce_signals)
        total += add("has_checkout", lead.has_checkout)
        total += add("has_email_capture", lead.has_email_capture)
        total += add("platform_shopify", lead.platform == "Shopify")
        total += add("platform_bigcommerce", lead.platform == "BigCommerce")
        total += add("platform_woo", lead.platform == "WooCommerce")
        total += add("icp_high_confidence", lead.icp_confidence == "High")
        total += add("icp_medium_confidence", lead.icp_confidence == "Medium")
        total += add("icp_fashion", "Fashion" in lead.icp_type)
        total += add("icp_luxury", "Luxury" in lead.icp_type)
        total += add("icp_beauty", "Beauty" in lead.icp_type)

        score = min(100, total)

        if score >= 65:
            tier = "A"
        elif score >= 40:
            tier = "B"
        else:
            tier = "C"

        scored = ScoredLead(lead=lead, score=score, tier=tier, score_breakdown=breakdown)

        logger.debug(
            f"[Scorer] {lead.company_name[:30]:30s} | "
            f"Score: {score:3d} | Tier: {tier} | "
            f"Signals: {', '.join(k for k in breakdown)}"
        )

        return scored

    def score_batch(self, leads: list[Lead]) -> list[ScoredLead]:
        scored = [self.score(lead) for lead in leads]
        # Sort by score descending
        scored.sort(key=lambda x: x.score, reverse=True)

        a = sum(1 for s in scored if s.tier == "A")
        b = sum(1 for s in scored if s.tier == "B")
        c = sum(1 for s in scored if s.tier == "C")

        logger.info(f"[Scorer] Scored {len(scored)} leads: A={a} B={b} C={c}")
        return scored

    def filter_by_tier(self, scored: list[ScoredLead], min_tier: str = "B") -> list[ScoredLead]:
        """Filter to A+B tier only (or customize threshold)."""
        tier_order = {"A": 3, "B": 2, "C": 1}
        min_val = tier_order.get(min_tier, 1)
        return [s for s in scored if tier_order.get(s.tier, 0) >= min_val]
