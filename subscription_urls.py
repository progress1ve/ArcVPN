"""Canonical client link shared by the cabinet, Telegram, QR and import pages."""


def shared_subscription_url(origin: str, sub_id: str) -> str:
    # Mark new imports without reinterpreting previously issued bare URLs.
    return f"{origin.rstrip('/')}/sub/{sub_id}?hwid=1"
