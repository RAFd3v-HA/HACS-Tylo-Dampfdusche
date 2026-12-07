import logging

from homeassistant.components.binary_sensor import (
    BinarySensorEntity,
    BinarySensorDeviceClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.util import dt as dt_util

from . import DOMAIN

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities
) -> None:
    data = hass.data.get(DOMAIN, {}).get(entry.entry_id)
    if not data:
        _LOGGER.error(
            "Tylö Dampfdusche Lokal binary_sensor: controller not found for entry %s", entry.entry_id
        )
        return

    controller = data["controller"]
    async_add_entities(
        [TyloSaunaOnlineBinarySensor(controller), TyloSaunaExtraLightBinarySensor(controller)]
    )
    data["extras"].async_add_binary_sensor(async_add_entities)
    _LOGGER.info("Tylö Dampfdusche Lokal online binary_sensor added")


class TyloSaunaOnlineBinarySensor(BinarySensorEntity):
    """Online/offline indicator + diagnostics attributes (always available)."""

    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_has_entity_name = True
    _attr_translation_key = "online"

    def __init__(self, controller) -> None:
        self._controller = controller
        self._device_id = getattr(controller, "device_id", controller.host)

        self._attr_unique_id = f"tylo_elite_steam_{self._device_id}_online"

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
        # Important: this entity must always be available, even if the sauna is offline.
        return True

    @property
    def is_on(self) -> bool:
        return bool(self._controller.is_online())

    @property
    def extra_state_attributes(self):
        last_dt = getattr(self._controller, "last_rx_dt", None)
        seconds_ago = None
        if last_dt is not None:
            seconds_ago = int((dt_util.utcnow() - last_dt).total_seconds())

        pinned = getattr(self._controller, "telemetry_host", None)
        last_ip = getattr(self._controller, "last_rx_ip", None)

        attrs = {
            # Config / options
            "guid": getattr(self._controller, "guid", None),
            "endpoint_source": getattr(self._controller, "endpoint_source", None),

            # Last seen (no separate sensor -> no Activity spam)
            "last_seen": last_dt,
            "seconds_ago": seconds_ago,

            # Where telemetry actually came from
            "last_rx_ip": last_ip,
            "last_rx_port": getattr(self._controller, "last_rx_port", None),
            "pinned_telemetry_host": pinned,
            "effective_telemetry_host": pinned or last_ip,

            # Effective endpoint (runtime truth)
            "effective_host": getattr(self._controller, "host", None),
            "control_port": getattr(self._controller, "control_port", None),

            # Counters
            "rx_packets": getattr(self._controller, "rx_packets", 0),
            "tx_packets": getattr(self._controller, "tx_packets", 0),
        }

        # Экспериментальная диагностика steam/aroma (показываем только если включено).
        if bool(getattr(self._controller, "experimental_aroma", False)):
            attrs.update(
                {
                    "experimental_aroma": True,
                    "last_aroma_name": getattr(self._controller, "last_aroma_name", None),
                    "last_aroma_flag": getattr(self._controller, "last_aroma_flag", None),
                    "last_aroma_seen": getattr(self._controller, "last_aroma_dt", None),
                }
            )

        return attrs

    async def async_added_to_hass(self) -> None:
        self._controller.register_callback(self.async_write_ha_state)

    async def async_will_remove_from_hass(self) -> None:
        self._controller.unregister_callback(self.async_write_ha_state)


class TyloSaunaExtraLightBinarySensor(TyloSaunaOnlineBinarySensor):
    """Read-only status of the Elite panel's additional light."""

    _attr_device_class = None
    _attr_entity_category = None
    _attr_icon = "mdi:lightbulb"
    _attr_translation_key = "panel_light"

    def __init__(self, controller) -> None:
        super().__init__(controller)
        self._attr_unique_id = f"tylo_elite_steam_{self._device_id}_extra_light"

    @property
    def available(self) -> bool:
        return self._controller.is_online() and self.is_on is not None

    @property
    def is_on(self) -> bool | None:
        return self._controller.extra_light_on

    @property
    def extra_state_attributes(self) -> None:
        return None
