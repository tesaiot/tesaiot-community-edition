# SPDX-License-Identifier: Apache-2.0
"""The CSV template the API offers for download must pass the API's own check.

Its two example Trust M UIDs were 56 hex characters where the parser requires
54, so importing the unmodified template failed on every row.
"""
import importlib.util
from pathlib import Path

PARSER = Path(__file__).resolve().parents[2] / 'api' / 'utils' / 'csv_parser.py'
spec = importlib.util.spec_from_file_location('csv_parser_under_test', PARSER)
csv_parser = importlib.util.module_from_spec(spec)
spec.loader.exec_module(csv_parser)


def test_downloadable_template_passes_its_own_validation():
    parser = csv_parser.TrustMCSVParser

    result = parser.validate_csv_file(parser.generate_template_csv())

    assert result['errors'] == []
    assert result['device_count'] == 2
