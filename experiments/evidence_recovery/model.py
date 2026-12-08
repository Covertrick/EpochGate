"""Reuse the shared model transport; importing this module makes no API call."""
from bridge import V2, adapter

make_model = adapter(V2, "model").make_model
