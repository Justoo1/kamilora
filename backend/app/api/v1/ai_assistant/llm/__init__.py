"""Provider abstraction for the AI Assistant.

One normalized message/tool dialect lives in ``types.py``; every provider is a
translation layer at the wire (``providers/``), constructed through
``factory.py``. Nothing outside this package speaks a provider's wire format.
"""
