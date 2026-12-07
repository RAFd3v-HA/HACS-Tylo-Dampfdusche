import logging
from datetime import datetime, timezone

from homeassistant.components.sensor import (
    SensorEntity,
    SensorDeviceClass,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory, UnitOfTemperature, UnitOfTime
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.device_registry import DeviceInfo

from . import DOMAIN
from .steam_diagnostics import OPERATING_STATE_OPTIONS, WATER_LEVEL_OPTIONS

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities
) -> None:
    data = hass.data.get(DOMAIN, {}).get(entry.entry_id)
    if not data:
        _LOGGER.error("Tylö Dampfdusche Lokal sensor: controller not found for entry %s", entry.entry_id)
        return

    controller = data["controller"]
    async_add_entities(
        [
            TyloSaunaTimeToOff(controller),
            TyloSaunaFaultCode(controller),
            TyloSaunaFaultMessage(controller),
            TyloSaunaPrograms(controller),
        ]
    )
    _LOGGER.info("Tylö Dampfdusche Lokal sensors added")
    data["extras"].async_add_sensor(async_add_entities)

    pending_sensors = {
        "tank_water_temperature_c": TyloSaunaTankWaterTemperature,
        "system_runtime_minutes": TyloSaunaSystemRuntime,
        "tank_water_level": TyloSaunaTankWaterLevel,
        "operating_state": TyloSaunaOperatingState,
        "cleanup_count": TyloSaunaCleanupCount,
        "error_log_entries": TyloSaunaErrorLog,
        "humidity_cur_pct": TyloSaunaHumidity,
        "humidity_set_pct": TyloSaunaHumiditySetpoint,
    }

    @callback
    def async_discover_sensors() -> None:
        discovered = []
        for field in tuple(pending_sensors):
            if field.startswith("humidity_") and controller.humidity_sensor_available is not True:
                continue
            if getattr(controller, field) is not None:
                discovered.append(pending_sensors.pop(field)(controller))
        if not pending_sensors:
            controller.unregister_callback(async_discover_sensors)
        if discovered:
            async_add_entities(discovered)

    controller.register_callback(async_discover_sensors)
    entry.async_on_unload(lambda: controller.unregister_callback(async_discover_sensors))
    async_discover_sensors()


class _BaseTyloSensor(SensorEntity):
    def __init__(self, controller) -> None:
        self._controller = controller
        self._device_id = getattr(controller, "device_id", controller.host)

    @property
    def device_info(self) -> DeviceInfo:
        return DeviceInfo(
            identifiers={(DOMAIN, self._device_id)},
            name=self._controller.name,
            manufacturer="Tylo",
            model="Elite",
        )

    async def async_added_to_hass(self) -> None:
        self._controller.register_callback(self.async_write_ha_state)

    async def async_will_remove_from_hass(self) -> None:
        self._controller.unregister_callback(self.async_write_ha_state)


class TyloSaunaTimeToOff(_BaseTyloSensor):
    """Remaining time until auto-off (minutes)."""

    _attr_device_class = SensorDeviceClass.DURATION
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_native_unit_of_measurement = "min"

    def __init__(self, controller) -> None:
        super().__init__(controller)
        self._attr_name = f"{controller.name} time to off"
        self._attr_unique_id = f"tylo_elite_steam_{self._device_id}_time_to_off"

    @property
    def available(self) -> bool:
        # This entity represents telemetry data — when offline, it should be unavailable.
        return bool(self._controller.is_online())

    @property
    def native_value(self) -> int | None:
        if self._controller.stop_rem_min is None:
            return None
        return int(self._controller.stop_rem_min)


class TyloSaunaFaultCode(_BaseTyloSensor):
    """Last fault code (door cancel etc.)."""

    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, controller) -> None:
        super().__init__(controller)
        self._attr_name = f"{controller.name} fault code"
        self._attr_unique_id = f"tylo_elite_steam_{self._device_id}_fault_code"

    @property
    def available(self) -> bool:
        # Diagnostics should always be available.
        return True

    @property
    def native_value(self) -> int | None:
        fault = getattr(self._controller, "last_fault", None)
        return int(fault.code) if fault else None


class TyloSaunaFaultMessage(_BaseTyloSensor):
    """Last fault message."""

    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, controller) -> None:
        super().__init__(controller)
        self._attr_name = f"{controller.name} fault message"
        self._attr_unique_id = f"tylo_elite_steam_{self._device_id}_fault_message"

    @property
    def available(self) -> bool:
        return True

    @property
    def native_value(self) -> str | None:
        fault = getattr(self._controller, "last_fault", None)
        return str(fault.message) if fault and fault.message else None


class TyloSaunaPrograms(_BaseTyloSensor):
    """Schedule / programs from the Tylo calendar."""

    _MODE_NAMES = {0: "Bath", 1: "Standby"}

    def __init__(self, controller) -> None:
        super().__init__(controller)
        self._attr_name = f"{controller.name} programs"
        self._attr_unique_id = f"tylo_elite_steam_{self._device_id}_programs"
        self._attr_icon = "mdi:calendar-clock"

    @property
    def available(self) -> bool:
        return bool(self._controller.is_online())

    @property
    def native_value(self) -> str | None:
        entries = getattr(self._controller, "schedule", [])
        if not entries:
            return "No programs"
        lines = []
        for e in entries:
            line = self._format_entry(e)
            if line:
                lines.append(line)
        return " | ".join(lines) if lines else "No programs"

    @property
    def extra_state_attributes(self) -> dict:
        entries = getattr(self._controller, "schedule", [])
        return {
            "program_count": len(entries),
            "programs": [self._entry_to_dict(e) for e in entries],
        }

    def _format_entry(self, entry) -> str | None:
        if not entry.enabled or entry.ready_at_utc is None:
            return None
        start_dt = datetime.fromtimestamp(entry.ready_at_utc, tz=timezone.utc)
        start_str = start_dt.strftime("%H:%M")
        if entry.stop_after_min:
            from datetime import timedelta
            end_dt = start_dt + timedelta(minutes=entry.stop_after_min)
            end_str = end_dt.strftime("%H:%M")
        else:
            end_str = "?"
        mode = self._MODE_NAMES.get(entry.mode, f"mode{entry.mode}")
        if entry.favorite_index is not None:
            favs = getattr(self._controller, "favorites", {})
            fav = favs.get(entry.favorite_index)
            settings = fav.name if fav and fav.name else f"FAV#{entry.favorite_index}"
        elif entry.temp_c is not None:
            settings = f"{entry.temp_c:.0f}°C"
        else:
            settings = ""
        return f"{start_str}\u2013{end_str} {mode} {settings}".strip()

    def _entry_to_dict(self, entry) -> dict:
        d = {
            "slot": entry.slot,
            "ready_at_utc": entry.ready_at_utc,
            "stop_after_min": entry.stop_after_min,
            "mode": self._MODE_NAMES.get(entry.mode, entry.mode),
        }
        if entry.favorite_index is not None:
            favs = getattr(self._controller, "favorites", {})
            fav = favs.get(entry.favorite_index)
            d["favorite"] = fav.name if fav and fav.name else f"FAV#{entry.favorite_index}"
        if entry.temp_c is not None:
            d["temp_c"] = entry.temp_c
        return d


class TyloSaunaHumidity(_BaseTyloSensor):
    """Current humidity % (Combi/Steam setups)."""

    _attr_device_class = SensorDeviceClass.HUMIDITY
    _attr_native_unit_of_measurement = "%"
    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(self, controller) -> None:
        super().__init__(controller)
        self._attr_name = f"{controller.name} humidity"
        self._attr_unique_id = f"tylo_elite_steam_{self._device_id}_humidity"

    @property
    def available(self) -> bool:
        return bool(self._controller.humidity_sensor_available and self._controller.is_online())

    @property
    def native_value(self) -> int | None:
        return self._controller.humidity_cur_pct


class TyloSaunaHumiditySetpoint(_BaseTyloSensor):
    """Humidity setpoint % (Combi/Steam setups)."""

    _attr_device_class = SensorDeviceClass.HUMIDITY
    _attr_native_unit_of_measurement = "%"

    def __init__(self, controller) -> None:
        super().__init__(controller)
        self._attr_name = f"{controller.name} humidity setpoint"
        self._attr_unique_id = f"tylo_elite_steam_{self._device_id}_humidity_setpoint"

    @property
    def available(self) -> bool:
        return bool(self._controller.humidity_sensor_available and self._controller.is_online())

    @property
    def native_value(self) -> int | None:
        return self._controller.humidity_set_pct


class TyloSaunaTankWaterTemperature(_BaseTyloSensor):
    """Current water temperature inside the steam generator tank."""

    _attr_device_class = SensorDeviceClass.TEMPERATURE
    _attr_has_entity_name = True
    _attr_native_unit_of_measurement = UnitOfTemperature.CELSIUS
    _attr_should_poll = False
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_suggested_display_precision = 1
    _attr_translation_key = "tank_water_temperature"

    def __init__(self, controller) -> None:
        super().__init__(controller)
        self._attr_unique_id = f"tylo_elite_steam_{self._device_id}_tank_water_temperature"

    @property
    def available(self) -> bool:
        return (
            bool(self._controller.is_online())
            and self._controller.has_current_tank_water_temperature()
        )

    @property
    def native_value(self) -> float | None:
        return self._controller.tank_water_temperature_c


class TyloSaunaSystemRuntime(_BaseTyloSensor):
    """Cumulative system runtime as reported by the controller."""

    _attr_device_class = SensorDeviceClass.DURATION
    _attr_has_entity_name = True
    _attr_native_unit_of_measurement = UnitOfTime.MINUTES
    _attr_should_poll = False
    _attr_state_class = SensorStateClass.TOTAL_INCREASING
    _attr_translation_key = "system_runtime"

    def __init__(self, controller) -> None:
        super().__init__(controller)
        self._attr_unique_id = f"tylo_elite_steam_{self._device_id}_system_runtime"

    @property
    def available(self) -> bool:
        return bool(self._controller.is_online()) and self.native_value is not None

    @property
    def native_value(self) -> int | None:
        return self._controller.system_runtime_minutes


class _SteamDiagnosticsSensor(_BaseTyloSensor):
    """A steam sensor available after its value has been reported."""

    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(self, controller) -> None:
        super().__init__(controller)
        self._attr_unique_id = f"tylo_elite_steam_{self._device_id}_{self._attr_translation_key}"

    @property
    def available(self) -> bool:
        return bool(self._controller.is_online()) and self.native_value is not None


class TyloSaunaTankWaterLevel(_SteamDiagnosticsSensor):
    """Water level in the steam generator tank."""

    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options = list(WATER_LEVEL_OPTIONS)
    _attr_translation_key = "tank_water_level"

    @property
    def native_value(self) -> str | None:
        return self._controller.tank_water_level


class TyloSaunaOperatingState(_SteamDiagnosticsSensor):
    """Operating state reported by the steam generator."""

    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options = list(OPERATING_STATE_OPTIONS)
    _attr_translation_key = "operating_state"

    @property
    def native_value(self) -> str | None:
        return self._controller.operating_state


class TyloSaunaCleanupCount(_SteamDiagnosticsSensor):
    """Cumulative cleanup count reported by the steam generator."""

    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_state_class = SensorStateClass.TOTAL_INCREASING
    _attr_translation_key = "cleanup_count"

    @property
    def native_value(self) -> int | None:
        return self._controller.cleanup_count


class TyloSaunaErrorLog(_SteamDiagnosticsSensor):
    """Number and metadata of entries in the controller's error history."""

    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_translation_key = "error_log"

    @property
    def native_value(self) -> int | None:
        entries = self._controller.error_log_entries
        return len(entries) if entries is not None else None

    @property
    def extra_state_attributes(self) -> dict:
        error_log = self._controller.error_log_entries
        if error_log is None:
            return {}

        entries = []
        for entry in error_log:
            fields = {
                "index": entry.index,
                "code": entry.code,
                "raised_at": entry.raised_at,
                "acknowledged": entry.acknowledged,
                "board": entry.board,
            }
            entries.append({key: value for key, value in fields.items() if value is not None})
        return {"entries": entries}
