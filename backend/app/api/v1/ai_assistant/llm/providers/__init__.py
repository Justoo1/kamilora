# Importing a provider module runs its @register decorator — the factory's
# registry is populated by these imports, so every new provider is added here.
from . import anthropic, gemini, ollama, openai  # noqa: F401
