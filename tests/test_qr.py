"""Нашият QR код (core/qr.py) се чете от независим четец — този на OpenCV."""
import numpy as np
import pytest

from core import qr

cv2 = pytest.importorskip("cv2")


def прочети(текст: str) -> str:
    m = np.array(qr.matrix(текст), dtype=np.uint8)
    картина = np.pad((1 - m) * 255, 4, constant_values=255).astype(np.uint8)
    картина = np.kron(картина, np.ones((8, 8), np.uint8))
    прочетено, _, _ = cv2.QRCodeDetector().detectAndDecode(картина)
    return прочетено


@pytest.mark.parametrize("текст", [
    "A",                                                                       # версия 1
    "https://app.dometria.app/scan?k=0123456789abcdef0123456789abcdef",       # адресът с ключ (версия 5)
    "http://192.168.100.74:8090/scan?k=" + "f" * 32,
    "x" * 100,                                                                 # версия 6: четири блока
    "y" * 140,                                                                 # версия 8: блокове с различна дължина
])
def test_кодът_се_чете(текст):
    assert прочети(текст) == текст


def test_размерът_расте_с_текста_и_има_граница():
    assert len(qr.matrix("A")) == 21 and len(qr.matrix("x" * 70)) == 37
    with pytest.raises(ValueError):
        qr.matrix("x" * 400)
    assert qr.svg("A").startswith("<svg") and "viewBox=\"0 0 29 29\"" in qr.svg("A")
