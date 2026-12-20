from pathlib import Path


SOURCE = Path("webapp/src/views/HomeFlowPreview.svelte")


def test_react_cabinet_keeps_import_on_the_same_user_gesture():
    source = Path("webapp/src/cabinet/screens/ConnectScreen.tsx").read_text(encoding="utf-8")
    handler = source.split("function importApp()", 1)[1].split("return <section", 1)[0]
    assert "new URL(subKey.import_url, location.origin)" in handler
    assert "bridge.searchParams.set('client', 'incy')" in handler
    assert "openExternal(bridge.href)" in handler
    assert "await " not in handler
    assert "onClick={importApp}" in source
    assert "Поддерживается" in source
    assert "intent://" not in source


def test_incy_import_keeps_custom_scheme_navigation_inside_user_click():
    source = SOURCE.read_text(encoding="utf-8")

    assert "new URL(subKey.import_url)" in source
    assert "bridge.searchParams.set('client', 'incy')" in source
    assert "openExternal(bridge.href)" in source
    assert "encryptIncyLink(subKey.sub_url" not in source
    assert "intent://" not in source


def test_both_client_cards_use_supported_badge():
    source = SOURCE.read_text(encoding="utf-8")

    assert "<em>Поддерживается</em>" in source
    assert "'Рекомендуем'" not in source


def test_desktop_connection_flow_is_vertically_centered():
    source = SOURCE.read_text(encoding="utf-8")

    assert ".connect-page { display: flex; flex-direction: column; justify-content: center;" in source
    header = source.split('class="connect-page-head"', 1)[1].split('</header>', 1)[0]
    assert 'aria-label="Назад"' in header and 'on:click={handleNativeBack}' in header


def test_devices_offer_one_shared_copy_action_outside_the_list():
    source = SOURCE.read_text(encoding="utf-8")
    assert 'toggleDeviceLinks' not in source and 'fetchDeviceLinks' not in source
    assert 'reserve_sub_url' not in source and 'alternate_sub_url' not in source
    devices = source.split("{:else if settingsPage === 'devices'}", 1)[1].split(
        "{:else if settingsPage === 'notifications'}", 1)[0]
    assert devices.count("copyText(subKey.sub_url") == 1
    assert devices.index("copyText(subKey.sub_url") < devices.index("{#each registeredDevices")
    assert 'confirmRestoreDevice' in devices and 'confirmReleaseDevice' in devices
