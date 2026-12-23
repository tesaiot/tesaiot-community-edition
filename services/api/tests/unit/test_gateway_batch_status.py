# SPDX-License-Identifier: Apache-2.0
# Copyright TESAIoT Platform contributors

"""A gateway's batch is stored for the devices that are in service."""

import asyncio

import pytest

pytest.importorskip('flask')
pytest.importorskip('jwt')
pytest.importorskip('requests')

from loading import Api  # noqa: E402

rules = Api('ce_api_gateway_rules')
rules.stand_in('core.database')
auth = rules.load('core.auth')

api = Api('ce_api_gateway_batch')
api.stand_in('core.database')
api.stand_in('core.auth', device_out_of_service=auth.device_out_of_service)
api.stand_in('services.telemetry_cache_service')
api.stand_in('services.api_key_security_service')
api.stand_in('utils.device_name')
api.stand_in('controllers.telemetry')
batch = api.load('services.device_auth_service')


class Devices:
    def __init__(self, *rows):
        self.rows = [dict(row) for row in rows]

    def find_one(self, query, *_):
        return next((r for r in self.rows if all(r.get(k) == v for k, v in query.items())), None)

    def update_one(self, query, change):
        row = self.find_one(query)
        if row:
            row.update(change['$set'])


class Telemetry:
    def __init__(self):
        self.rows = []

    def insert_one(self, row):
        self.rows.append(row)


class Database:
    def __init__(self, *devices):
        self.devices, self.telemetry = Devices(*devices), Telemetry()


def child(name, status):
    return {'device_id': name, 'status': status, 'parent_gateway_id': 'gate'}


def send(children):
    service = batch.DeviceAuthService()
    service._db = Database({'device_id': 'gate', 'status': 'active', 'type': 'gateway'}, *children)
    body = [{'device_uuid': c['device_id'], 'telemetry': {'temperature': 20}} for c in children]
    answer = asyncio.run(service.process_gateway_telemetry_batch('gate', body))
    return answer, service._db


@pytest.mark.parametrize('status', ('inactive', 'maintenance', 'decommissioned', 'suspended', 'blocked', 'revoked'))
def test_a_child_out_of_service_is_left_out(status):
    answer, db = send([child('on', 'active'), child('off', status)])

    assert answer['processed'] == 1
    assert answer['total'] == 2
    assert [e['device'] for e in answer['errors']] == ['off']
    assert [row['device_id'] for row in db.telemetry.rows] == ['on']
    assert 'last_seen' not in db.devices.find_one({'device_id': 'off'})


@pytest.mark.parametrize('status', ('active', 'registered', 'a-status-nobody-knows'))
def test_a_child_in_service_is_stored(status):
    answer, db = send([child('on', status)])

    assert answer['processed'] == 1
    assert answer['errors'] == []
    assert [row['device_id'] for row in db.telemetry.rows] == ['on']
