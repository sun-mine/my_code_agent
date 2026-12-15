"""Layered configuration support."""


def merge_layers(layers):
    """Combine configuration layers.

    This starter implementation only handles a single flat layer.
    """
    if not layers:
        return {}
    return dict(layers[-1])

