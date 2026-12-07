import logging
from typing import Any

from homeassistant.components.light import LightEntity, ColorMode
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.device_registry import DeviceInfo

from . import DOMAIN

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry, async_add_entities) -> None:
    data = hass.data.get(DOMAIN, {}).get(entry.entry_id)
    if not data:
        _LOGGER.error("Tylö Dampfdusche Lokal light: controller not found for entry %s", entry.entry_id)
        return

    controller = data["controller"]
    async_add_entities([TyloSaunaLight(controller)])
    data["extras"].async_add_light(async_add_entities)
    _LOGGER.info("Tylö Dampfdusche Lokal light entity added")

    @callback
    def async_discover_aux_light() -> None:
        if controller.aux_light is None:
            return
        controller.unregister_callback(async_discover_aux_light)
        async_add_entities([TyloSaunaAuxLight(controller)])

    controller.register_callback(async_discover_aux_light)
    entry.async_on_unload(lambda: controller.unregister_callback(async_discover_aux_light))
    async_discover_aux_light()


class TyloSaunaLight(LightEntity):
    _attr_has_entity_name = True
    _attr_translation_key = "main_light"
    _attr_supported_color_modes = {ColorMode.ONOFF}
    _attr_color_mode = ColorMode.ONOFF

    def __init__(self, controller) -> None:
        self._controller = controller
        self._device_id = getattr(controller, "device_id", controller.host)
        self._attr_unique_id = f"tylo_elite_steam_{self._device_id}_light"

    @property
    def device_info(self) -> DeviceInfo:
        return DeviceInfo(
            identifiers={(DOMAIN, self._device_id)},
            name=self._controller.name,
            manufacturer="Tylo",
            model="Elite",
        )

    @property
    def available(self) -> bool:
        return bool(self._controller.is_online())

    async def async_added_to_hass(self) -> None:
        self._controller.register_callback(self.async_write_ha_state)

    async def async_will_remove_from_hass(self) -> None:
        self._controller.unregister_callback(self.async_write_ha_state)

    @property
    def is_on(self) -> bool | None:
        return self._controller.light

    async def async_turn_on(self, **kwargs: Any) -> None:
        self._controller.light_on()

    async def async_turn_off(self, **kwargs: Any) -> None:
        self._controller.light_off()


class TyloSaunaAuxLight(TyloSaunaLight):
    """The separately switched light configured on the AUX 0 output."""

    _attr_translation_key = "aux_light"
    _attr_should_poll = False

    def __init__(self, controller) -> None:
        super().__init__(controller)
        self._attr_unique_id = f"tylo_elite_steam_{self._device_id}_aux0_light"

    @property
    def available(self) -> bool:
        return super().available and self._controller.aux_light is not None

    @property
    def is_on(self) -> bool | None:
        report = self._controller.aux_light
        return report.active if report is not None else None

    async def async_turn_on(self, **kwargs: Any) -> None:
        self._controller.set_aux_light(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        self._controller.set_aux_light(False)
