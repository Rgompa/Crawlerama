from crawalerama.analysis import FlowAnalyzer
from crawalerama.crawler import AuthorizedCrawler


def test_redaction_removes_common_credentials() -> None:
    value = "password=hunter2\nAuthorization: Bearer abc.def_123\napi_key: secret-value"

    redacted = FlowAnalyzer._redact(value)

    assert "hunter2" not in redacted
    assert "abc.def_123" not in redacted
    assert "secret-value" not in redacted


def test_csv_fence_is_removed() -> None:
    assert FlowAnalyzer._strip_code_fence("```csv\nID,Title\n1,Login\n```") == "ID,Title\n1,Login"


def test_normalize_url_strips_fragment_and_trailing_slash() -> None:
    assert AuthorizedCrawler._normalize_url("https://example.test/path/#section") == "https://example.test/path"
