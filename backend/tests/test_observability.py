import json
import logging

from app.services import observability


def test_log_sanitizer_redacts_common_secrets():
    value = observability.sanitize_log_text(
        "Authorization: Bearer abc.def.ghi api_key=sk-example123456 password=secret-value"
    )
    assert "abc.def.ghi" not in value
    assert "sk-example123456" not in value
    assert "secret-value" not in value
    assert value.count("[REDACTED]") >= 3


def test_json_formatter_adds_correlation_without_secret():
    formatter = observability.JsonFormatter()
    record = logging.LogRecord("test", logging.INFO, __file__, 1, "token=%s", ("sensitive-value",), None)
    with observability.correlation_context("request-test-123"):
        body = json.loads(formatter.format(record))
    assert body["correlation_id"] == "request-test-123"
    assert "sensitive-value" not in body["message"]


async def test_http_correlation_id_is_returned_and_validated(client):
    response = await client.get("/api/health", headers={"X-Correlation-ID": "client-request-123"})
    assert response.headers["x-correlation-id"] == "client-request-123"

    generated = await client.get("/api/health", headers={"X-Correlation-ID": "bad id with spaces"})
    assert generated.headers["x-correlation-id"] != "bad id with spaces"
    assert len(generated.headers["x-correlation-id"]) == 32
