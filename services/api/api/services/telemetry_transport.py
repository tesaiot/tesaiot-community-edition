"""Which transport a stored telemetry reading arrived on, from the labels its writer left."""

_LABELS = {
    'mqtt': ('mqtt', 'mqtts', 'mqtt_bridge', 'mqtt_bridge_vault', 'mqtt_ingest', 'live_mqtt_stream'),
    'https': ('https', 'http', 'api', 'api_v1_telemetry', 'device_api', 'device_api_batch',
              'https_ingest', 'http_ingest', 'https_api', 'authenticated_api', 'uuid_authenticated',
              'mobile_proxy', 'gateway_proxy'),
    'ws': ('ws', 'wss', 'websocket', 'native_websocket', 'mqtt_websocket'),
}
_TRANSPORT = {label: transport for transport, labels in _LABELS.items() for label in labels}


def transport_of(*labels):
    """The transport of the first label that names one; None when none does (never guessed)."""
    for label in labels:
        transport = _TRANSPORT.get(str(label or '').lower())
        if transport:
            return transport
    return None
