from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any

from packages.common.schemas import NDREvent, PincodeCheckResult, TMSShipment, TMSWriteResult


class TMSAdapterError(Exception):
    """Base error for TMS adapter operations."""

    def __init__(self, message: str, status_code: int | None = None, error_code: str | None = None):
        super().__init__(message)
        self.status_code = status_code
        self.error_code = error_code


class TMSClientError(TMSAdapterError):
    """4xx non-retryable client or validation error from the TMS."""


class TMSRetryableError(TMSAdapterError):
    """429/5xx/timeout retryable error from the TMS."""


class BaseTMSProvider(ABC):
    """Carrier-agnostic TMS provider contract.

    Implement this interface and register it in `tms_adapter.factory` to swap in
    a real carrier TMS with zero changes to orchestrator, safety-guard, ops-audit,
    api-gateway, or frontend.
    """

    @abstractmethod
    async def list_open_ndrs(
        self,
        page: int = 1,
        per_page: int = 50,
        status: str = "open",
        api_key: str | None = None,
    ) -> dict[str, Any]:
        """Return a single page: {'data': list[NDREvent], 'page': int, 'per_page': int, 'total': int, 'next_page': int | None}."""

    @abstractmethod
    async def get_ndr_by_awb(self, awb: str, api_key: str | None = None) -> NDREvent | None:
        """Fetch the NDR event for an AWB (with shipment fallback if needed)."""

    @abstractmethod
    async def get_shipment(self, awb: str, api_key: str | None = None) -> TMSShipment:
        """Fetch live shipment status, address, payment mode, opt-out flag, and timeline."""

    @abstractmethod
    async def check_pincode(self, pincode: str, api_key: str | None = None) -> PincodeCheckResult:
        """Check whether a pincode is valid and serviceable by the carrier."""

    @abstractmethod
    async def schedule_reattempt(
        self,
        awb: str,
        ndr_id: str,
        date_str: str,
        slot: str,
        note: str = "",
        api_key: str | None = None,
    ) -> TMSWriteResult:
        """Idempotently schedule a delivery re-attempt."""

    @abstractmethod
    async def update_address(
        self,
        awb: str,
        ndr_id: str,
        line1: str,
        landmark: str,
        city: str,
        pincode: str,
        api_key: str | None = None,
    ) -> TMSWriteResult:
        """Idempotently update a shipment's delivery address after pincode validation."""

    @abstractmethod
    async def switch_to_prepaid(
        self,
        awb: str,
        ndr_id: str,
        api_key: str | None = None,
    ) -> TMSWriteResult:
        """Idempotently switch a COD shipment to prepaid and retrieve its payment link."""

    @abstractmethod
    async def confirm_rto(
        self,
        awb: str,
        ndr_id: str,
        reason: str,
        api_key: str | None = None,
    ) -> TMSWriteResult:
        """Idempotently confirm Return-to-Origin (RTO)."""

    @abstractmethod
    async def opt_out(
        self,
        awb: str,
        ndr_id: str,
        api_key: str | None = None,
    ) -> TMSWriteResult:
        """Idempotently record customer opt-out (STOP)."""

    async def create_sandbox_ndr(
        self,
        reason_code: str,
        language: str = "en",
        customer_name: str = "Demo Customer",
        api_key: str | None = None,
    ) -> NDREvent:
        """Optional sandbox helper to seed a fresh NDR event for live demos."""
        raise NotImplementedError("create_sandbox_ndr is only supported by sandbox providers")

    async def close(self) -> None:
        """Release underlying HTTP resources."""
        return None
