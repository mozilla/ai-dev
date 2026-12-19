"""genai-prices cost lookup."""

from __future__ import annotations

import dataclasses
import functools
import json
import logging
import os
from decimal import Decimal
from pathlib import Path
from typing import TYPE_CHECKING

import httpx2
from genai_prices import Usage as GenaiUsage
from genai_prices import calc_price
from genai_prices.data_snapshot import (
    DataSnapshot,
    get_snapshot,
    set_custom_snapshot,
)
from genai_prices.types import (
    ClauseEquals,
    ModelInfo,
    ModelPrice,
    Provider,
    _providers_from_raw,  # pyright: ignore[reportPrivateUsage]
)
from genai_prices.update_prices import UpdatePrices

if TYPE_CHECKING:
    from .usage import TokenUsage

logger = logging.getLogger(__name__)

# Together AI exposes per-model token pricing in its model-list endpoint.
# genai-prices' bundled ``together`` provider lags frontier models (GLM,
# DeepSeek-V3, ...), so we overlay the live, authoritative rates from here.
_TOGETHER_MODELS_URL = "https://api.together.xyz/v1/models"
_TOGETHER_TIMEOUT = httpx2.Timeout(timeout=10, connect=5)

# OpenAI preview models have no genai-prices entry, so their runs would
# report $0; overlay their rates here. Drop entries once upstream has them.
_OPENAI_PRICE_OVERRIDES: dict[str, ModelPrice] = {}


def _decimal_or_none(value: object) -> Decimal | None:
    """Coerce a JSON number to ``Decimal``; ``None`` for anything else."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return Decimal(str(value))


def _together_model_prices(models: object) -> dict[str, ModelPrice]:
    """Map a Together ``/v1/models`` payload to ``{model_id: ModelPrice}``.

    Together's ``pricing.input``/``output`` are USD per million tokens, matching
    genai-prices' ``*_mtok`` units directly. Entries priced per-hour/per-image
    (both token rates zero) are skipped, as are non-numeric payloads.
    """
    prices: dict[str, ModelPrice] = {}
    if not isinstance(models, list):
        return prices
    for entry in models:
        if not isinstance(entry, dict):
            continue
        model_id = entry.get("id")
        pricing = entry.get("pricing")
        if not isinstance(model_id, str) or not isinstance(pricing, dict):
            continue
        input_mtok = _decimal_or_none(pricing.get("input"))
        output_mtok = _decimal_or_none(pricing.get("output"))
        if input_mtok is None or output_mtok is None:
            continue
        if not input_mtok and not output_mtok:
            continue
        # Only carry a cache-read rate when Together publishes a discounted one;
        # a zero/absent value must stay None so cached tokens aren't billed free.
        cached_input = _decimal_or_none(pricing.get("cached_input"))
        prices[model_id] = ModelPrice(
            input_mtok=input_mtok,
            output_mtok=output_mtok,
            cache_read_mtok=cached_input or None,
        )
    return prices


def _overlay_model_prices(
    provider: Provider, priced: dict[str, ModelPrice]
) -> Provider:
    """Return a copy of *provider* with live prices overlaid onto its models.

    Existing models are repriced in place (matched case-insensitively by id);
    unknown models are appended with an exact-match clause.
    """
    by_id = {model.id.lower(): model for model in provider.models}
    for model_id, model_price in priced.items():
        existing = by_id.get(model_id.lower())
        if existing is not None:
            by_id[model_id.lower()] = dataclasses.replace(existing, prices=model_price)
        else:
            by_id[model_id.lower()] = ModelInfo(
                id=model_id,
                match=ClauseEquals(equals=model_id),
                prices=model_price,
            )
    return dataclasses.replace(provider, models=list(by_id.values()))


def _apply_provider_overlay(provider_id: str, priced: dict[str, ModelPrice]) -> None:
    """Overlay *priced* onto *provider_id* in the active snapshot, if present."""
    snapshot = get_snapshot()
    providers = list(snapshot.providers)
    for index, provider in enumerate(providers):
        if provider.id == provider_id:
            providers[index] = _overlay_model_prices(provider, priced)
            break
    else:
        return
    set_custom_snapshot(
        DataSnapshot(providers=providers, from_auto_update=snapshot.from_auto_update)
    )


def _snapshot_from_file(path: str) -> DataSnapshot:
    """Load a prices snapshot from a pre-fetched data.json.

    A host whose runs cannot reach raw.githubusercontent.com fetches the
    payload ahead of time and names the file in GENAI_PRICES_DATA_FILE.
    Mirrors UpdatePrices.fetch() minus the GET.
    """
    with Path(path).open("rb") as f:
        raw_payload = json.load(f)
    if not isinstance(raw_payload, list):
        raise ValueError("Expected prices payload to be a provider array")
    return DataSnapshot(_providers_from_raw(raw_payload), from_auto_update=True)


@functools.cache
def refresh_prices_snapshot() -> None:
    """Refresh the genai-prices snapshot once per process.

    Prefers a pre-fetched file (GENAI_PRICES_DATA_FILE) over the network;
    any failure falls back to the bundled snapshot as before.
    """
    data_file = os.environ.get("GENAI_PRICES_DATA_FILE")
    try:
        fresh = _snapshot_from_file(data_file) if data_file else UpdatePrices().fetch()
    except Exception:  # pylint: disable=broad-exception-caught
        logger.debug(
            "genai-prices refresh failed; using bundled snapshot", exc_info=True
        )
        return
    if fresh is not None:
        set_custom_snapshot(fresh)


@functools.cache
def augment_together_prices() -> None:
    """Overlay Together AI's live ``/v1/models`` pricing onto the active snapshot.

    Best-effort and run once per process: a missing ``TOGETHER_API_KEY``, a
    request failure, or an empty/absent ``together`` provider all leave the
    snapshot untouched (cost simply stays as genai-prices reports it).
    """
    api_key = os.environ.get("TOGETHER_API_KEY")
    if not api_key:
        return
    try:
        response = httpx2.get(
            _TOGETHER_MODELS_URL,
            headers={"Authorization": f"Bearer {api_key}"},
            timeout=_TOGETHER_TIMEOUT,
        )
        response.raise_for_status()
        priced = _together_model_prices(response.json())
    except Exception:  # pylint: disable=broad-exception-caught
        logger.debug(
            "Together price fetch failed; using genai-prices snapshot", exc_info=True
        )
        return
    if not priced:
        return
    _apply_provider_overlay("together", priced)


@functools.cache
def augment_openai_prices() -> None:
    """Overlay preview-model rates onto the ``openai`` provider.

    Run once per process, after the snapshot refresh. Overrides win over any
    price the snapshot may later publish for the same id — drop an entry from
    ``_OPENAI_PRICE_OVERRIDES`` once upstream's rate should take over.
    """
    _apply_provider_overlay("openai", _OPENAI_PRICE_OVERRIDES)


def request_cost(model: str, usage: TokenUsage) -> float | None:
    """Compute USD cost for one request via genai-prices, or None on failure.

    Args:
        model: ``provider:model`` spec (e.g. ``anthropic:claude-opus-4-7``); bare
            model names log a warning and skip cost accumulation.
        usage: Token counts for the request being priced.
    """
    refresh_prices_snapshot()
    spec = model.split(":", 1)
    if len(spec) != 2:
        logger.warning(
            "request_cost: model %r missing 'provider:' prefix; "
            "cost will not be tracked for this call",
            model,
        )
        return None
    provider_id, model_ref = spec
    # genai-prices keys providers as "openai", not pydantic-ai's "openai-responses".
    provider_id = "openai" if provider_id == "openai-responses" else provider_id
    if provider_id == "together":
        augment_together_prices()
    elif provider_id == "openai":
        augment_openai_prices()
    try:
        price = calc_price(
            GenaiUsage(
                input_tokens=usage.input_tokens,
                output_tokens=usage.output_tokens,
                cache_read_tokens=usage.cache_read_tokens,
                cache_write_tokens=usage.cache_write_tokens,
            ),
            model_ref,
            provider_id=provider_id,
        )
    except LookupError:
        # An unknown or preview model has no price entry; skip cost quietly
        # rather than dumping a traceback for an expected condition.
        logger.debug("no genai-prices entry for %s; skipping cost", model)
        return None
    except Exception:  # pylint: disable=broad-exception-caught
        logger.debug("calc_price failed for %s", model, exc_info=True)
        return None
    return float(price.total_price)
