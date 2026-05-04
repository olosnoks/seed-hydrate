from .models import BusinessInput, EnrichmentResult

# Placeholder enrichment logic.
# Replace this implementation with external-source integrations in a future iteration.


def enrich(business: BusinessInput) -> EnrichmentResult:
    return EnrichmentResult(business_id=business.business_id)
