"""M-PESA STK Push provider boundary for customer rent payments.

There is no Daraja configuration or callback handling in this application yet.
The default provider is deliberately unavailable: it never sends a request and
never reports a payment as pending or successful. Replace this implementation
with a configured provider when the server-side integration is added.
"""


class DummyMpesaStkProvider:
    name = "mpesa_stk_push"

    @property
    def available(self):
        return False

    def initiate(self, *, amount, phone_number, account_reference):
        """Return a non-transactional unsupported result for now."""
        return {
            "available": False,
            "status": "unsupported",
            "message": "M-PESA STK Push is not available for this property yet.",
        }


_dummy_provider = DummyMpesaStkProvider()


def mpesa_stk_provider():
    """Return the future provider integration point, currently a safe stub."""
    return _dummy_provider
