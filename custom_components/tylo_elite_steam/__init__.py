import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryNotReady

from .const import (
    CONF_DEBUG_RECORDING,
    CONF_GUID,
    CONF_HOST,
    CONF_NAME,
    CONF_PORT,
    CONF_EXPERIMENTAL_AROMA,
    DOMAIN,
    DEFAULT_CONTROL_PORT,
)

_LOGGER = logging.getLogger(__name__)

# Важно: platform `button` подключаем, но сущности создаём только при включённых экспериментальных опциях,
# чтобы это не влияло на обычных пользователей.
PLATFORMS = ["climate", "light", "number", "sensor", "select", "binary_sensor", "button"]

# Интеграция использует только config entries (config flow) и не поддерживает YAML.
# Раньше тут был `CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)`, но в разных версиях HA
# `homeassistant.helpers.config_validation`/этот хелпер мог меняться, из-за чего интеграция могла не
# загрузиться вообще и пропадала из списка “Add integration”.
# Поэтому намеренно не определяем CONFIG_SCHEMA: это безопасно и совместимо.


async def async_setup(hass: HomeAssistant, config: dict) -> bool:
    """Integration init (no YAML)."""
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up a Tylö Dampfdusche Lokal config entry."""
    from .controller import SaunaController
    from .extra_features import ShowerExtras
    from .runtime_discovery import RuntimeDiscovery
    from .storage import EndpointStore

    # Options override data (so OptionsFlow changes take effect)
    cfg = {**entry.data, **entry.options}

    host = str(cfg[CONF_HOST]).strip()
    port = int(cfg.get(CONF_PORT, DEFAULT_CONTROL_PORT))
    name = cfg.get(CONF_NAME, "Tylö Dampfdusche Lokal")

    guid = cfg.get(CONF_GUID)  # may exist for discovery-based setup
    experimental_aroma = bool(cfg.get(CONF_EXPERIMENTAL_AROMA, False))
    debug_recording = bool(cfg.get(CONF_DEBUG_RECORDING, False))

    controller = SaunaController(
        hass=hass,
        host=host,
        port=port,
        name=name,
        guid=guid,
        experimental_aroma=experimental_aroma,
        debug_recording=debug_recording,
    )

    # Stable id for device/entities (do NOT use host here, because host can change via OptionsFlow)
    controller.device_id = entry.entry_id
    controller.configured_host = host
    controller.configured_port = port
    controller.entry_id = entry.entry_id

    extras = ShowerExtras(hass, entry, controller)
    await extras.async_setup()
    domain_data = hass.data.setdefault(DOMAIN, {})
    domain_data[entry.entry_id] = {"controller": controller, "entry": entry, "extras": extras}

    # Ensure runtime discovery listener exists (shared across entries) to adapt to changing control ports.
    if "_runtime_discovery" not in domain_data:
        # Shared persistent endpoint cache + shared runtime discovery listener.
        store = EndpointStore(hass)
        await store.async_load()
        domain_data["_endpoint_store"] = store
        domain_data["_runtime_discovery"] = RuntimeDiscovery(hass, store)
    elif "_endpoint_store" not in domain_data:
        store = EndpointStore(hass)
        await store.async_load()
        domain_data["_endpoint_store"] = store

    # If GUID is missing (e.g. legacy entry) try to restore it from endpoint cache.
    # This is only safe when the mapping is unambiguous:
    # - exact host match, or
    # - singleton cache (only one sauna known).
    try:
        store = domain_data.get("_endpoint_store")
        if not guid and store:
            guessed_guid = store.find_guid_for_host(host) or store.singleton_guid()
            if guessed_guid:
                hass.config_entries.async_update_entry(
                    entry,
                    data={**entry.data, CONF_GUID: guessed_guid},
                )
                guid = guessed_guid
                controller.guid = guessed_guid
    except Exception:  # noqa: BLE001
        pass

    runtime_discovery: RuntimeDiscovery = domain_data["_runtime_discovery"]
    if not runtime_discovery.is_running:
        await runtime_discovery.async_start()
    runtime_discovery.register(controller)

    # If we have a GUID and a cached endpoint, prefer it as the effective runtime endpoint.
    try:
        store = domain_data.get("_endpoint_store")
        if guid and store:
            rec = store.get(str(guid))
            if rec and rec.host and rec.port:
                controller.maybe_update_host(rec.host, source=str(rec.source or "cache"), guid=str(guid))
                controller.maybe_update_control_port(rec.port, source=str(rec.source or "cache"), src_ip=rec.host, guid=str(guid))
    except Exception:  # noqa: BLE001
        pass

    try:
        await controller.async_start()
    except OSError as err:
        await _async_stop_controller(hass, entry)
        raise ConfigEntryNotReady("Lokale Tylö-Verbindung nicht verfügbar") from err

    try:
        await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    except Exception:
        await _async_stop_controller(hass, entry)
        raise

    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload the entities and release the controller session."""
    if not await hass.config_entries.async_unload_platforms(entry, PLATFORMS):
        return False
    await _async_stop_controller(hass, entry)
    return True


async def _async_stop_controller(hass: HomeAssistant, entry: ConfigEntry) -> None:
    data = hass.data.get(DOMAIN, {}).get(entry.entry_id)
    controller = data["controller"] if data else None

    if controller:
        try:
            await controller.async_stop()
        except Exception:  # noqa: BLE001
            _LOGGER.exception("Tylö Dampfdusche Lokal: error stopping controller")

    if DOMAIN in hass.data:
        domain_data = hass.data[DOMAIN]
        domain_data.pop(entry.entry_id, None)
        runtime_discovery = domain_data.get("_runtime_discovery")
        if runtime_discovery and controller:
            try:
                runtime_discovery.unregister(controller)
            except Exception:  # noqa: BLE001
                pass

        # Stop listener when no entries remain (only the shared key left).
        if runtime_discovery and len([k for k in domain_data.keys() if not str(k).startswith("_")]) == 0:
            try:
                await runtime_discovery.async_stop()
            except Exception:  # noqa: BLE001
                pass
            domain_data.pop("_runtime_discovery", None)



async def async_remove_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Remove maintenance storage when the config entry is removed."""
    from .extra_features import ShowerExtras

    await ShowerExtras.async_remove_storage(hass, entry)
