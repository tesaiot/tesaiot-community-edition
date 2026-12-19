# SPDX-License-Identifier: Apache-2.0
"""A bulk import says why each row was not created.

create_device logs its own errors and returns None, so a duplicate device id
was reported as "'NoneType' object has no attribute 'get'", after credentials
had already been generated for that id.
"""
import importlib.util
from pathlib import Path

SOURCE = Path(__file__).resolve().parents[2] / 'api' / 'utils' / 'bulk_create.py'
spec = importlib.util.spec_from_file_location('bulk_create_under_test', SOURCE)
bulk_create = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bulk_create)

ROWS = [{'device_id': 'old'}, {'device_id': 'new'}, {'device_id': 'broken'}]


def run(skip_duplicates):
    attempted = []

    def create(row):
        attempted.append(row['device_id'])
        return None if row['device_id'] == 'broken' else {'device_id': row['device_id']}

    created, failed = bulk_create.create_each(ROWS, create, {'old'}.__contains__, skip_duplicates)
    return attempted, [c['device_id'] for c in created], {f['device_id']: f['error'] for f in failed}


def test_an_existing_id_is_listed_and_never_created_again():
    attempted, created, failed = run(skip_duplicates=False)

    assert attempted == ['new', 'broken']
    assert created == ['new']
    assert failed == {
        'old': 'A device with this ID already exists',
        'broken': 'The device could not be created; the API log has the reason',
    }


def test_skip_duplicates_leaves_an_existing_id_out_of_both_lists():
    attempted, created, failed = run(skip_duplicates=True)

    assert attempted == ['new', 'broken']
    assert created == ['new']
    assert list(failed) == ['broken']
