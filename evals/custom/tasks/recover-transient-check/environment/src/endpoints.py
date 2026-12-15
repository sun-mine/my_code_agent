"""Endpoint selection."""


def choose_endpoint(endpoints, start_index):
    """Choose an endpoint.

    This starter implementation ignores health and circular scanning.
    """
    return endpoints[start_index]["url"]

