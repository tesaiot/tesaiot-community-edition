# SPDX-License-Identifier: Apache-2.0
# Copyright TESAIoT Platform contributors
"""Which time a reading is stored under: the device's own, or the time it arrived.

A board may have no clock, or a wrong one, so its time is used only when it says
which timezone it is in and lies close to the moment of arrival.
"""

from datetime import datetime, timedelta, timezone

MAX_AGE = timedelta(days=7)
MAX_AHEAD = timedelta(minutes=5)


def unreadable(reported):
    """True when a client sent a time that is not ISO 8601 text; sending none is fine."""
    if reported is None or reported == '':
        return False
    if not isinstance(reported, str):
        return True
    try:
        datetime.fromisoformat(reported.replace('Z', '+00:00'))
    except ValueError:
        return True
    return False


def resolve_time(reported, received_at):
    """Return (timestamp, 'device' | 'server') for a reading that arrived at received_at."""
    if isinstance(reported, str):
        try:
            moment = datetime.fromisoformat(reported.replace('Z', '+00:00'))
        except ValueError:
            moment = None
        if (moment is not None and moment.tzinfo is not None
                and -MAX_AHEAD <= received_at - moment <= MAX_AGE):
            return moment.astimezone(timezone.utc), 'device'
    return received_at, 'server'


def refusal(reported, received_at):
    """For a reading the device keeps until it is stored, whose time must not be replaced:
    None when resolve_time takes it as it is, else "too_old" or "bad_time"."""
    if resolve_time(reported, received_at)[1] == 'device':
        return None
    try:
        moment = datetime.fromisoformat(reported.replace('Z', '+00:00'))
        return 'too_old' if received_at - moment > MAX_AGE else 'bad_time'
    except (AttributeError, TypeError, ValueError):  # no time, unreadable, or without a zone
        return 'bad_time'
