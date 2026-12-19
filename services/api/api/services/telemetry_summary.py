"""Totals for the dashboard from one grouped pass over the last 24 hours.

A message is one (device, time, metadata); counting the distinct ones again for
every figure took about 30 s on a million rows.
"""

# one row per (hour, device, transport): messages, and those of the last 15 minutes
DAILY_SQL = """
    SELECT time_bucket('1 hour', time) AS hour, device_id, forwarded_by, source,
           COUNT(*), COUNT(*) FILTER (WHERE time >= NOW() - INTERVAL '15 minutes')
    FROM (
        SELECT device_id, time, metadata->>'forwarded_by' AS forwarded_by,
               metadata->>'source' AS source
        FROM device_telemetry
        WHERE organization_id = %s AND time >= NOW() - INTERVAL '24 hours'
        GROUP BY device_id, time, metadata
    ) AS messages
    GROUP BY 1, 2, 3, 4
"""


def summarize(rows, transport_of):
    """Rows of DAILY_SQL to the figures the daily card shows."""
    hours, devices, live_devices = {}, set(), set()
    protocol = {"mqtt": 0, "https": 0, "ws": 0, "other": 0}
    live = 0
    for hour, device_id, forwarded_by, source, messages, recent in rows:
        hours[hour] = hours.get(hour, 0) + messages
        devices.add(device_id)
        transport = transport_of(forwarded_by, source)
        protocol[transport if transport in protocol else "other"] += messages
        if recent:
            live += recent
            live_devices.add(device_id)
    peak_at = max(hours, key=hours.get) if hours else None
    return {
        "total": sum(hours.values()),
        "hours": hours,
        "peak_at": peak_at,
        "peak": hours.get(peak_at, 0),
        "devices": devices,
        "live": live,
        "live_devices": live_devices,
        "protocol": protocol,
    }
