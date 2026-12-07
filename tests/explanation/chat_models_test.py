import threading
import time
from unittest import mock

import groq
import httpx2
import pytest
from langchain_core.exceptions import (
    ContextOverflowError,
    ModelAPIError,
    ModelAuthenticationError,
    ModelInvalidRequestError,
    ModelRateLimitError,
    ModelTimeoutError,
)
from langchain_core.messages import AIMessage, HumanMessage
from langchain_google_genai.chat_models import ChatGoogleGenerativeAIError

from src.api.models.explanation_models import ModelChoice
from src.explanation import config
from src.explanation.chat_models import (
    InvalidOutputError,
    ModelCallError,
    OutOfTimeError,
    ask_model,
    classify_error,
)

CHOICE = ModelChoice(provider="gemini", model_id="m")


def _groq_err(cls, msg, status_code=400):
    err = cls.__new__(cls)
    Exception.__init__(err, msg)
    err.status_code = status_code
    err.response = None
    err.body = None
    return err


@pytest.mark.parametrize(("exc", "expected"), [
    (httpx2.TimeoutException("t"), "timeout"),
    (ModelTimeoutError("t"), "timeout"),
    (_groq_err(groq.APIStatusError, "big", 413), "too_large"),
    (ModelRateLimitError("Request too large: reduce your message size"), "too_large"),
    (ModelRateLimitError("429"), "rate_limit"),
    (_groq_err(groq.BadRequestError, "json_validate_failed"), "invalid_output"),
    (ModelAuthenticationError("401"), "auth"),
    (ModelInvalidRequestError("400"), "bad_request"),
    (ContextOverflowError("ctx"), "bad_request"),
    (ChatGoogleGenerativeAIError("g"), "bad_request"),
    (ModelAPIError("500"), "unavailable"),
    (httpx2.TransportError("net"), "unavailable"),
    (ValueError("bug"), None),
])
def test_classify_error(exc, expected):
    assert classify_error(exc) == expected


def _call(invoke_fn, *, parse=None, deadline_offset=30, max_output_tokens=100):
    seen_tokens = []

    class M:
        def invoke(self, msgs, **kw):
            return invoke_fn(msgs)

    def factory(choice, timeout, max_tokens):
        seen_tokens.append(max_tokens)
        return M()

    res = ask_model(
        CHOICE, [HumanMessage("hi")], parse=parse, run_name="t",
        create_model=factory, timeout_seconds=10,
        deadline=time.monotonic() + deadline_offset,
        max_output_tokens=max_output_tokens, cancelled=threading.Event(),
    )
    return res, seen_tokens


def test_ask_model_retries_truncated_and_invalid_output_once_and_reraises_bugs():
    with mock.patch.object(config, "RETRY_WAIT_SECONDS", 0):
        # Truncated first reply doubles max_output_tokens; second succeeds.
        replies = iter([
            AIMessage(content="cut", response_metadata={"finish_reason": "MAX_TOKENS"}, usage_metadata={"input_tokens": 5, "output_tokens": 10, "total_tokens": 15}),
            AIMessage(content="ok", response_metadata={"finish_reason": "stop"}, usage_metadata={"input_tokens": 5, "output_tokens": 4, "total_tokens": 9}),
        ])
        out, tokens = _call(lambda _: next(replies), max_output_tokens=100)
        assert out == "ok" and tokens == [100, 200]

        # parse raising InvalidOutputError retries once, then raises ModelCallError.
        def bad_parse(_):
            raise InvalidOutputError("missing")

        with pytest.raises(ModelCallError) as exc:
            _call(lambda _: AIMessage(content="x"), parse=bad_parse, max_output_tokens=50)
        assert exc.value.kind == "invalid_output" and len(exc.value.failures) == 2

    # Unexpected exceptions propagate directly instead of becoming ModelCallError.
    with pytest.raises(ValueError, match="bug"):
        _call(lambda _: (_ for _ in ()).throw(ValueError("bug")))


def test_ask_model_rate_limit_backoff_auth_and_deadline():
    err_with_ms = ModelRateLimitError("429")
    err_with_ms.headers = {"retry-after-ms": "1500"}
    attempts = 0

    def flaky(_):
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise err_with_ms
        return AIMessage(content="ok")

    with mock.patch("src.explanation.chat_models._wait_or_cancel") as wait_mock:
        out, _ = _call(flaky)
    assert out == "ok" and wait_mock.call_args[0][0] == 1.5

    # Wait exceeding MAX_RETRY_WAIT_SECONDS gives up without sleeping.
    err_long = ModelRateLimitError("429")
    err_long.headers = {"retry-after-ms": str((config.MAX_RATE_LIMIT_WAIT_SECONDS + 10) * 1000)}
    with pytest.raises(ModelCallError) as exc, mock.patch("src.explanation.chat_models._wait_or_cancel") as wait_mock:
        _call(lambda _: (_ for _ in ()).throw(err_long))
    assert exc.value.kind == "rate_limit" and not wait_mock.called

    # Auth fails immediately without retry; low deadline raises OutOfTimeError.
    auth_calls = 0

    def auth_fail(_):
        nonlocal auth_calls
        auth_calls += 1
        raise ModelAuthenticationError("bad key")

    with pytest.raises(ModelCallError) as exc:
        _call(auth_fail)
    assert exc.value.kind == "auth" and auth_calls == 1

    with pytest.raises(OutOfTimeError):
        _call(lambda _: AIMessage(content="ok"), deadline_offset=1)