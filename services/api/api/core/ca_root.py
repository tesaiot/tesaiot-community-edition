# SPDX-License-Identifier: Apache-2.0
# Copyright TESAIoT Platform contributors

"""The Root CA certificate on its own, out of a PEM chain.

A development board and many small TLS libraries take exactly one CA
certificate. The Server-TLS bundles carry it as ca-root.pem beside the chain.
"""

import re

from cryptography import x509
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import serialization

_PEM = re.compile(r'-----BEGIN CERTIFICATE-----.*?-----END CERTIFICATE-----', re.DOTALL)


def root_ca_pem(chain_pem):
    """PEM of the one self-signed certificate in the chain.

    None when the chain has no self-signed certificate or more than one, so a
    bundle never carries a file that only looks like the root.
    """
    roots = {}
    for block in _PEM.findall(chain_pem or ''):
        try:
            cert = x509.load_pem_x509_certificate(block.encode())
            cert.verify_directly_issued_by(cert)  # own name and own signature
        except (ValueError, TypeError, InvalidSignature):
            continue
        roots[cert.public_bytes(serialization.Encoding.DER)] = cert
    if len(roots) != 1:
        return None
    (cert,) = roots.values()
    return cert.public_bytes(serialization.Encoding.PEM).decode()
