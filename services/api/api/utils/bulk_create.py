# Copyright TESAIoT Platform contributors
# SPDX-License-Identifier: Apache-2.0
"""Create the rows of a bulk import one by one and keep a reason for each failure."""
from typing import Any, Callable, Dict, List, Tuple

EXISTS = 'A device with this ID already exists'
NOT_CREATED = 'The device could not be created; the API log has the reason'


def create_each(
    rows: List[Dict[str, Any]],
    create: Callable[[Dict[str, Any]], Any],
    exists: Callable[[str], bool],
    skip_duplicates: bool,
) -> Tuple[List[Dict[str, str]], List[Dict[str, str]]]:
    """Return (created, failed) for the rows.

    An existing id is checked before `create`, which makes credentials for the
    id before it inserts. `create` may return None after logging its own error.
    """
    created, failed = [], []
    for row in rows:
        device_id = row.get('device_id')
        try:
            if device_id and exists(device_id):
                if not skip_duplicates:
                    failed.append({'device_id': device_id, 'error': EXISTS})
                continue
            device = create(row)
            if not device:
                failed.append({'device_id': device_id or 'unknown', 'error': NOT_CREATED})
                continue
            created.append({'device_id': device.get('device_id'), 'status': 'created'})
        except Exception as error:
            if skip_duplicates and 'already exists' in str(error).lower():
                continue
            failed.append({'device_id': device_id or 'unknown', 'error': str(error)})
    return created, failed
