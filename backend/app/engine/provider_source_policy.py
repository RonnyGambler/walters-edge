"""Central, exact-scope source policy used by the default WolfEdge runtime.

The shipped catalog is deliberately empty. This module does not approve providers,
infer competitions, or perform I/O; approvals must arrive as a reviewed catalog
snapshot with explicit rights and activation metadata.
"""
from __future__ import annotations

from app.engine.provider_source_catalog import (
    ProviderSourceCatalog,
    ProviderSourceRequest,
)


DEFAULT_PROVIDER_SOURCE_CATALOG = ProviderSourceCatalog(
    version="wolfedge-provider-catalog-empty-2027-01-02",
    records=(),
)


def resolve_exact_provider_scope(
    *,
    provider,
    category: str,
    params: dict,
    intended_use: str,
    endpoint: str | None = None,
) -> ProviderSourceRequest:
    """Build a request only from explicit call-site scope; never infer aliases.

    The provider name must be its exact adapter name. Sport and competition must
    be explicit params, and endpoint must come from an adapter endpoint resolver
    or a direct client's exact endpoint argument.
    """
    provider_name = getattr(provider, "name", None)
    if not isinstance(provider_name, str) or not provider_name.strip():
        raise ValueError("provider name is required for source authorization")
    if not isinstance(params, dict):
        raise TypeError("provider params must be a dict")

    sport = params.get("sport")
    competition = params.get("competition")
    if not isinstance(sport, str) or not sport.strip():
        raise ValueError("explicit sport scope is required")
    if not isinstance(competition, str) or not competition.strip():
        raise ValueError("explicit competition scope is required")
    if not isinstance(endpoint, str) or not endpoint.strip():
        raise ValueError("exact endpoint scope is required")

    return ProviderSourceRequest(
        provider=provider_name,
        sport=sport,
        competition=competition,
        category=category,
        endpoint=endpoint,
        intended_use=intended_use,
    )


def build_provider_source_gate(
    catalog: ProviderSourceCatalog = DEFAULT_PROVIDER_SOURCE_CATALOG,
):
    """Return a gate bound to one immutable catalog snapshot."""
    if not isinstance(catalog, ProviderSourceCatalog):
        raise TypeError("catalog must be a ProviderSourceCatalog")
    return catalog.registry_gate(resolve_exact_provider_scope)
