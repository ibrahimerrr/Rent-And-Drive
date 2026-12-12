from processor import inspect_document_bytes, parse_object_path

VALID_PNG_BYTES = (
    b"\x89PNG\r\n\x1a\n"
    b"\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x02\x00\x00\x00\x90wS\xde"
    b"\x00\x00\x00\x0cIDATx\x9cc\xf8\xcf\xc0\x00\x00\x03\x01\x01\x00\x18\xdd\x8d\xb0"
    b"\x00\x00\x00\x00IEND\xaeB`\x82"
)


def test_parse_object_path():
    booking_id, doc_type = parse_object_path("bookings/bk-1234567890/driver_license_a1b2c3_id.png")
    assert booking_id == "bk-1234567890"
    assert doc_type == "driver_license"

    booking_id2, doc_type2 = parse_object_path("bookings/bk-999/selfie_ff0011_me.jpg")
    assert booking_id2 == "bk-999"
    assert doc_type2 == "selfie"

    assert parse_object_path("other/random.txt") == (None, None)


def test_inspect_document_bytes_valid_png():
    result = inspect_document_bytes(VALID_PNG_BYTES)
    assert result["verified"] is True
    assert result["detected_format"] == "PNG"
    assert result["dimensions"] == "1x1"
    assert result["file_size_bytes"] == len(VALID_PNG_BYTES)
    assert len(result["sha256"]) == 64


def test_inspect_document_bytes_invalid():
    result = inspect_document_bytes(b"plain text not an image")
    assert result["verified"] is False
    assert result["detected_format"] == "UNKNOWN"
