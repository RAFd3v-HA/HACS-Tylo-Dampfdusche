"""External LED driver and maintenance tracking for a steam shower."""

from __future__ import annotations

from asyncio import Lock
from collections.abc import Callable
from datetime import date, datetime, timedelta
from typing import TYPE_CHECKING, Any

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
)
from homeassistant.components.button import ButtonEntity
from homeassistant.components.light import ColorMode, LightEntity
from homeassistant.components.sensor import SensorDeviceClass, SensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import (
    ATTR_ENTITY_ID,
    SERVICE_TURN_OFF,
    SERVICE_TURN_ON,
    STATE_OFF,
    STATE_ON,
)
from homeassistant.core import (
    CALLBACK_TYPE,
    Event,
    EventStateChangedData,
    HomeAssistant,
    callback,
)
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity import Entity
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.event import (
    async_track_entity_registry_updated_event,
    async_track_state_change_event,
    async_track_time_change,
)
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .const import (
    CONF_LED_DRIVER,
    CONF_MAINTENANCE_INTERVAL,
    DOMAIN,
    LED_DRIVER_DOMAINS,
    TYLO_CONTROL_PLATFORMS,
)

if TYPE_CHECKING:
    from .controller import SaunaController

_LAST_SERVICE = "last_service_date"


def _maintenance_store(hass: HomeAssistant, entry_id: str) -> Store[dict[str, str]]:
    return Store(hass, 1, f"{DOMAIN}.maintenance.{entry_id}", atomic_writes=True)


class ShowerExtras:
    """Keep the shower's optional LED binding and maintenance schedule."""

    def __init__(
        self, hass: HomeAssistant, entry: ConfigEntry, controller: SaunaController
    ) -> None:
        self.hass = hass
        self.entry_id = entry.entry_id
        self.device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name=controller.name,
            manufacturer="Tylo",
            model="Elite",
        )
        self._entry = entry
        self._led_id: str | None = entry.options.get(CONF_LED_DRIVER)
        self._interval: int | None = entry.options.get(CONF_MAINTENANCE_INTERVAL) or None
        self._last_service: date | None = None
        self._store = _maintenance_store(hass, entry.entry_id)
        self._write_lock = Lock()
        self._maintenance_listeners: set[Callable[[], None]] = set()

    async def async_setup(self) -> None:
        """Restore the maintenance baseline and refresh status at local midnight."""
        if self._interval is None:
            return

        stored = await self._store.async_load()
        if stored and isinstance(raw_date := stored.get(_LAST_SERVICE), str):
            try:
                self._last_service = date.fromisoformat(raw_date)
            except ValueError:
                pass
        if self._last_service is None:
            await self.async_mark_serviced()

        self._entry.async_on_unload(
            async_track_time_change(
                self.hass, self._async_refresh_maintenance, hour=0, minute=0, second=0
            )
        )

    @staticmethod
    async def async_remove_storage(hass: HomeAssistant, entry: ConfigEntry) -> None:
        """Remove maintenance data when the config entry is removed."""
        await _maintenance_store(hass, entry.entry_id).async_remove()

    @property
    def next_maintenance(self) -> date | None:
        """Return the deadline in Home Assistant's local calendar."""
        if self._last_service is None or self._interval is None:
            return None
        return self._last_service + timedelta(days=self._interval)

    @property
    def maintenance_due(self) -> bool | None:
        """Report maintenance due on the deadline and on later days."""
        deadline = self.next_maintenance
        return None if deadline is None else dt_util.now().date() >= deadline

    @callback
    def async_add_maintenance_listener(self, listener: Callable[[], None]) -> CALLBACK_TYPE:
        """Notify an entity whenever the schedule or local date changes."""
        self._maintenance_listeners.add(listener)
        return lambda: self._maintenance_listeners.discard(listener)

    @callback
    def _async_refresh_maintenance(self, _now: datetime | None = None) -> None:
        for listener in tuple(self._maintenance_listeners):
            listener()

    async def async_mark_serviced(self) -> None:
        """Restart the maintenance interval without reloading the entry."""
        async with self._write_lock:
            today = dt_util.now().date()
            if self._last_service != today:
                await self._store.async_save({_LAST_SERVICE: today.isoformat()})
                self._last_service = today
            self._async_refresh_maintenance()

    @callback
    def async_add_light(self, async_add_entities: AddConfigEntryEntitiesCallback) -> None:
        if self._led_id:
            async_add_entities([ExternalLight(self, self._led_id)])

    @callback
    def async_add_sensor(self, async_add_entities: AddConfigEntryEntitiesCallback) -> None:
        if self._interval is not None:
            async_add_entities([NextMaintenanceDate(self)])

    @callback
    def async_add_binary_sensor(self, async_add_entities: AddConfigEntryEntitiesCallback) -> None:
        if self._interval is not None:
            async_add_entities([MaintenanceDue(self)])

    @callback
    def async_add_button(self, async_add_entities: AddConfigEntryEntitiesCallback) -> None:
        if self._interval is not None:
            async_add_entities([MarkServiced(self)])


class _ShowerEntity(Entity):
    """Attach an optional entity to the native shower device."""

    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(self, extras: ShowerExtras) -> None:
        self._extras = extras
        self._attr_device_info = extras.device_info
        self._attr_unique_id = f"{DOMAIN}_{extras.entry_id}_{self._attr_translation_key}"


class ExternalLight(_ShowerEntity, LightEntity):
    """Switch an external LED driver and mirror its reported power state."""

    _attr_translation_key = "external_light"
    _attr_color_mode = ColorMode.ONOFF
    _attr_supported_color_modes = {ColorMode.ONOFF}

    def __init__(self, extras: ShowerExtras, source_id: str) -> None:
        super().__init__(extras)
        self._registry = er.async_get(extras.hass)
        self._source_registry_id = source_id
        self._tracked_entity_id: str | None = None
        self._source_subscriptions: tuple[CALLBACK_TYPE, ...] = ()

    def _source(self) -> er.RegistryEntry | None:
        source = self._registry.async_get(self._source_registry_id)
        if (
            source is None
            or source.platform in TYLO_CONTROL_PLATFORMS
            or source.domain not in LED_DRIVER_DOMAINS
        ):
            return None
        return source

    def _source_state(self, source: er.RegistryEntry | None) -> str | None:
        if source is None or source.disabled:
            return None
        state = self.hass.states.get(source.entity_id)
        if state is not None and state.state in (STATE_ON, STATE_OFF):
            return state.state
        return None

    @property
    def available(self) -> bool:
        return self._source_state(self._source()) is not None

    @property
    def is_on(self) -> bool | None:
        if (state := self._source_state(self._source())) is not None:
            return state == STATE_ON
        return None

    async def async_added_to_hass(self) -> None:
        """Listen for driver state and registry changes."""
        await super().async_added_to_hass()
        self.async_on_remove(self._async_unsubscribe_from_source)
        self._async_subscribe_to_source()

    @callback
    def _async_subscribe_to_source(self) -> None:
        source = self._source()
        if source is None:
            self._async_unsubscribe_from_source()
            return
        if source.entity_id == self._tracked_entity_id:
            return

        self._async_unsubscribe_from_source()
        self._tracked_entity_id = entity_id = source.entity_id
        self._source_subscriptions = (
            async_track_state_change_event(
                self.hass, entity_id, self._async_source_state_changed
            ),
            async_track_entity_registry_updated_event(
                self.hass, entity_id, self._async_source_registry_changed
            ),
        )

    @callback
    def _async_unsubscribe_from_source(self) -> None:
        for unsubscribe in self._source_subscriptions:
            unsubscribe()
        self._source_subscriptions = ()
        self._tracked_entity_id = None

    @callback
    def _async_source_state_changed(self, event: Event[EventStateChangedData]) -> None:
        self.async_set_context(event.context)
        self.async_write_ha_state()

    @callback
    def _async_source_registry_changed(
        self, event: Event[er.EventEntityRegistryUpdatedData]
    ) -> None:
        self._async_subscribe_to_source()
        self.async_set_context(event.context)
        self.async_write_ha_state()

    async def _async_switch(self, service: str) -> None:
        source = self._source()
        if (
            source is None
            or self._source_state(source) is None
            or not self.hass.services.has_service(source.domain, service)
        ):
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="led_driver_unavailable",
            )
        await self.hass.services.async_call(
            source.domain,
            service,
            {ATTR_ENTITY_ID: source.entity_id},
            blocking=True,
            context=self._context,
        )

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self._async_switch(SERVICE_TURN_ON)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self._async_switch(SERVICE_TURN_OFF)


class _MaintenanceSensor(_ShowerEntity):
    """Listen to changes in the maintenance schedule."""

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self.async_on_remove(
            self._extras.async_add_maintenance_listener(self.async_write_ha_state)
        )


class NextMaintenanceDate(_MaintenanceSensor, SensorEntity):
    """Date of the next maintenance deadline."""

    _attr_device_class = SensorDeviceClass.DATE
    _attr_icon = "mdi:calendar-clock"
    _attr_translation_key = "next_maintenance"

    @property
    def native_value(self) -> date | None:
        return self._extras.next_maintenance


class MaintenanceDue(_MaintenanceSensor, BinarySensorEntity):
    """Whether the maintenance deadline has been reached."""

    _attr_device_class = BinarySensorDeviceClass.PROBLEM
    _attr_translation_key = "maintenance_due"

    @property
    def is_on(self) -> bool | None:
        return self._extras.maintenance_due


class MarkServiced(_ShowerEntity, ButtonEntity):
    """Confirm maintenance on the local calendar date."""

    _attr_icon = "mdi:check"
    _attr_translation_key = "mark_serviced"

    async def async_press(self) -> None:
        await self._extras.async_mark_serviced()
