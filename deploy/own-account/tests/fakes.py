"""A scripted stand-in for a boto3 session; nothing here touches the network."""

from collections.abc import Callable
from typing import Any

from botocore.exceptions import ClientError


def client_error(code: str, message: str = "") -> ClientError:
    """A ClientError carrying ``code`` and ``message``."""
    return ClientError({"Error": {"Code": code, "Message": message}}, "Operation")


class FakeClient:
    """Records every call; answers from ``responses`` keyed by ``(service, method)``."""

    def __init__(self, service: str, log: list[tuple[str, str, dict]], responses: dict) -> None:
        self.service = service
        self.log = log
        self.responses = responses

    def __getattr__(self, method: str) -> Callable[..., Any]:
        def call(**params: Any) -> Any:
            self.log.append((self.service, method, params))
            answer = self.responses.get((self.service, method), {})
            if callable(answer):
                answer = answer(**params)
            if isinstance(answer, Exception):
                raise answer
            return answer

        return call


class FakeSession:
    """Builds ``FakeClient`` objects that share one call log."""

    def __init__(self, responses: dict | None = None) -> None:
        self.log: list[tuple[str, str, dict]] = []
        self.responses = responses or {}
        self.created: list[dict] = []

    def __call__(self, **kwargs: Any) -> "FakeSession":
        self.created.append(kwargs)
        return self

    def client(self, service: str) -> FakeClient:
        """A client for ``service``."""
        return FakeClient(service, self.log, self.responses)

    def operations(self) -> list[tuple[str, str]]:
        """The ordered ``(service, method)`` pairs called so far."""
        return [(service, method) for service, method, _ in self.log]
