"""Model adapters (fake first; openai_compat for real servers)."""

from contractpack.models.adapters.fake import FakeAdapter
from contractpack.models.adapters.openai_compat import OpenAICompatAdapter

__all__ = ["FakeAdapter", "OpenAICompatAdapter"]
