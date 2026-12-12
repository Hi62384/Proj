"""Read the authenticated App Server catalog without creating an inference turn."""
from .config import validate_model_settings


def read_model_catalog(rpc):
    """Return visible model IDs and supported reasoning levels; fail on broken pagination."""
    models = {}
    cursor = None
    seen = set()
    for _ in range(100):
        params = {"limit": 100}
        if cursor is not None:
            params["cursor"] = cursor
        page = rpc.request("model/list", params)
        if not isinstance(page, dict) or not isinstance(page.get("data"), list):
            raise ValueError("Invalid Codex model catalog response.")
        for item in page["data"]:
            if not isinstance(item, dict) or item.get("hidden") or item.get("available") is False:
                continue
            model = item.get("model")
            if not model:
                continue
            try:
                validate_model_settings(model, "")
            except ValueError:
                continue
            efforts = None
            if isinstance(item.get("supportedReasoningEfforts"), list):
                efforts = []
                for entry in item["supportedReasoningEfforts"]:
                    effort = entry.get("reasoningEffort") if isinstance(entry, dict) else entry
                    if not isinstance(effort, str) or not effort:
                        continue
                    try:
                        validate_model_settings(model, effort)
                    except ValueError:
                        continue
                    if effort not in efforts:
                        efforts.append(effort)
            models[model] = efforts
        cursor = page.get("nextCursor")
        if cursor is None or cursor == "":
            return dict(sorted(models.items()))
        if not isinstance(cursor, str) or cursor in seen:
            raise ValueError("Codex model catalog returned an invalid or repeated cursor.")
        seen.add(cursor)
    raise ValueError("Codex model catalog exceeded the pagination limit.")
