"""Render validated events."""


def render_event(config, event):
    if type(event) is not dict or set(event) != {"tag", "message"}:
        raise ValueError("invalid event")
    tag = event["tag"]
    message = event["message"]
    if type(tag) is not str or not tag:
        raise ValueError("tag must be a non-empty string")
    if type(message) is not str:
        raise ValueError("message must be a string")
    return config.prefix + tag + config.separator + message

