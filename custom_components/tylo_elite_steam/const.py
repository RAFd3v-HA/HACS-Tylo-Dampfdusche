"""Tylö Dampfdusche Lokal integration constants."""

DOMAIN = "tylo_elite_steam"

# Config/option keys (entry.data / entry.options)
CONF_HOST = "host"
CONF_PORT = "port"
CONF_NAME = "name"
CONF_GUID = "guid"
CONF_RELAXED_TELEMETRY = "relaxed_telemetry"

# Экспериментальные функции (по умолчанию выключены).
# Включать только для отладки конкретных установок (например, steam + aroma).
CONF_EXPERIMENTAL_AROMA = "experimental_aroma"
CONF_DEBUG_RECORDING = "debug_recording"
CONF_LED_DRIVER = "led_driver"
CONF_MAINTENANCE_INTERVAL = "maintenance_interval_days"

LED_DRIVER_DOMAINS = ("light", "switch")
TYLO_CONTROL_PLATFORMS = (DOMAIN, "tylo_sauna", "tylo_dampfdusche")
MAX_MAINTENANCE_INTERVAL_DAYS = 36_500

# Legacy / fallback control port candidate.
# Important: the controller's effective control/telemetry UDP port is dynamic and may change after reboot.
# We keep a historical/observed port here only as a last-resort probe candidate.
DEFAULT_CONTROL_PORT = 42156
UDP_DISCOVERY_PORTS = (54377, 54378)

# Timing (observed official app behavior)
KEEPALIVE_INTERVAL = 15  # seconds
ONLINE_TIMEOUT_S = 300   # consider online if a packet was received within the last N seconds


