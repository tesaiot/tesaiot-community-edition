"""The QR code that the API draws for a device is a real picture that can be opened.

Pillow only draws these pictures here (from our own text); this test keeps that
path working whichever Pillow version is pinned.
"""
import base64
import importlib.util
import io
from pathlib import Path

from PIL import Image

_SERVICE = Path(__file__).resolve().parents[2] / 'api' / 'services' / 'qr_code_service.py'
_spec = importlib.util.spec_from_file_location('qr_code_service_under_test', _SERVICE)
_module = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_module)
QRCodeService = _module.QRCodeService

UID = "cdcd000800140035004e00540054004e003400310031003200320041"[:54]
DEVICE = "4797831a-e4cb-41f0-8dbc-e7de2dffe696"


def test_the_picture_is_a_png_with_black_and_white_squares(monkeypatch):
    monkeypatch.setenv("TESA_PROVISION_DOMAIN", "provision.example.test")
    made = QRCodeService.generate_qr_code(UID, DEVICE)

    assert made["qr_content"] == f"https://provision.example.test/factory?uid={UID}&device={DEVICE}"
    head, data = made["image_base64"].split(",", 1)
    assert head == "data:image/png;base64"
    picture = Image.open(io.BytesIO(base64.b64decode(data)))
    assert picture.format == "PNG"
    assert picture.width == picture.height and picture.width >= 21 * 10
    colours = {value for _count, value in picture.convert("L").getcolors()}
    assert colours == {0, 255}


def test_the_svg_is_made_too(monkeypatch):
    monkeypatch.setenv("TESA_PROVISION_DOMAIN", "provision.example.test")
    made = QRCodeService.generate_qr_code_svg(UID, DEVICE)
    assert "<svg" in str(made)
