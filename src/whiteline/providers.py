"""Small provider contract shared by Whiteline integrations."""
from typing import Callable, Protocol


class Provider(Protocol):
    """Common operations used by provider-aware clients."""

    def check(self) -> dict: ...

    def list_models(self) -> list[dict]: ...

    def measure(self, model: str, prompt: str, *, context: int, tokens: int) -> dict: ...

    def benchmark(self, model: str, *, context: int, tokens: int, repetitions: int,
                  progress: Callable[[str], None], cancellation=None) -> dict: ...
