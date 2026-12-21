"""Gateway calls. Stage 3 connects these to the mock payment pages."""


async def send_to_gateway(amount, method, reference):
    """Ask the gateway for paid, declined, or unconfirmed.

    # TEMP until Stage 3 calls POST /mock-gateway/pay.
    """
    _unused(amount, method, reference)
    raise ConnectionError(
        "The payment gateway is not available yet. Finish the mock gateway before taking online payments."
    )


async def send_refund_to_gateway(amount, method, reference):
    """Ask the gateway for refunded or failed.

    # TEMP until Stage 3 calls POST /mock-gateway/refund.
    """
    _unused(amount, method, reference)
    raise ConnectionError(
        "The refund gateway is not available yet. Finish the mock gateway before sending refunds."
    )


def _unused(amount, method, reference):
    """Keep the shared argument names in use until the real call is added."""
    return (amount, method, reference)
