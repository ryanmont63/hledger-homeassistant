"""The budget card is served and registered with the frontend."""

from homeassistant.components.frontend import DATA_EXTRA_MODULE_URL, UrlManager
from homeassistant.setup import async_setup_component

from custom_components.hledger.const import CARD_URL


async def _setup_with_frontend(hass) -> None:
    hass.data[DATA_EXTRA_MODULE_URL] = UrlManager(lambda *a: None, [])
    assert await async_setup_component(hass, "http", {})
    assert await async_setup_component(hass, "hledger", {})
    await hass.async_block_till_done()


async def test_card_registered_with_frontend(hass):
    await _setup_with_frontend(hass)
    assert f"{CARD_URL}?v=0.3.0" in hass.data[DATA_EXTRA_MODULE_URL].urls


async def test_card_served(hass, hass_client):
    await _setup_with_frontend(hass)
    client = await hass_client()
    resp = await client.get(CARD_URL)
    assert resp.status == 200
    assert 'customElements.define("hledger-budget-card"' in await resp.text()


async def test_setup_without_frontend(hass):
    assert await async_setup_component(hass, "hledger", {})
