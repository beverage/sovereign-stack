import os

from mollie import ClientSDK, Security

WALK_PRICE = {"currency": "EUR", "value": "4.00"}

_mollie = ClientSDK(security=Security(api_key=os.environ["MOLLIE_API_KEY"]))


def checkout_url(walk_id: str) -> tuple[str, str]:
    """Creates a payment for one walk. Returns the page where it is paid, and the payment's id."""
    payment = _mollie.payments.create(payment_request={
        "amount": WALK_PRICE,
        "description": f"Flanova walk {walk_id}",
        "redirect_url": f"https://flanova.example/thanks?walk={walk_id}",
    })
    return payment.links.checkout.href, payment.id
