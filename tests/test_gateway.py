"""Tests for the payment gateway stand-ins."""

import asyncio

import pytest

from app.services.gateway import send_refund_to_gateway, send_to_gateway


def test_payment_gateway_is_not_available_yet():
    """Online payment fails visibly until the mock gateway exists."""
    with pytest.raises(ConnectionError) as caught:
        asyncio.run(send_to_gateway(5000, "jazzcash", "pay-1"))
    assert "mock gateway" in str(caught.value)


def test_refund_gateway_is_not_available_yet():
    """A refund fails visibly until the mock gateway exists."""
    with pytest.raises(ConnectionError) as caught:
        asyncio.run(send_refund_to_gateway(5000, "jazzcash", "pay-1"))
    assert "mock gateway" in str(caught.value)
