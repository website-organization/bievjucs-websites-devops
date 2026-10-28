import re


def artifact_descriptor(value):
    return bool(
        isinstance(value, dict)
        and set(value) == {"slug", "commit", "sequence", "source_tree", "archive_sha256"}
        and isinstance(value["slug"], str)
        and len(value["slug"]) <= 80
        and re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", value["slug"])
        and type(value["sequence"]) is int
        and 0 <= value["sequence"] <= 999999999999
        and all(isinstance(value[key], str) and re.fullmatch(r"[0-9a-f]{40}", value[key]) for key in ["commit", "source_tree"])
        and isinstance(value["archive_sha256"], str)
        and re.fullmatch(r"[0-9a-f]{64}", value["archive_sha256"])
    )
