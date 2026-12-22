"""Prepare a disabled identity only for an account that has never had a key."""


async def prepare_identity(uid, devices):
    from database.db_trials import get_standard_trial_tariff
    from bot.services.friend_subscriptions import authority_server
    from bot.services.panels.factory import create_panel_client

    tariff = get_standard_trial_tariff()
    if not tariff:
        raise RuntimeError("standard_unavailable")
    server = authority_server()
    name = f"arc_user_{uid}"
    client = create_panel_client(server)
    try:
        # Never overwrite an existing remote identity or adopt a different account.
        if await client.get_user(name):
            raise RuntimeError("identity_in_use")
        identity = await client.add_client(0, name, expire_days=1, limit_ip=devices, enable=False)
        if not identity.get("vlessUuid"):
            raise RuntimeError("identity_unavailable")
        return {"uid": uid, "server": server["id"], "name": name,
                "uuid": identity["vlessUuid"], "tariff": tariff["id"]}
    finally:
        await client.close()
