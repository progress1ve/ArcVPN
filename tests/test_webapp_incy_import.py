from pathlib import Path


SOURCE = Path("webapp/src/views/HomeFlowPreview.svelte")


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
