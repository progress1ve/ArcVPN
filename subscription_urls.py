"""Public client links. Keep the existing key and change only the origin."""

ALTERNATE_ORIGIN = "https://arccnet.space"


def shared_subscription_url(origin: str, sub_id: str) -> str:
    # Mark new imports without reinterpreting previously issued bare URLs.
    return f"{origin.rstrip('/')}/sub/{sub_id}?hwid=1"
