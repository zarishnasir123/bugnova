from django.core.exceptions import ValidationError

from .models import ProjectRole


def validate_project_data(data):
    _require_fields_subset(data, {"name", "key", "description"})
    return {
        "name": _text(data, "name").strip(),
        "key": _text(data, "key"),
        "description": _text(data, "description"),
    }


def validate_add_member(data):
    _require_fields_subset(data, {"user_id", "role"})
    user_id = data.get("user_id")
    if type(user_id) is not int or not 0 < user_id < 2**63:
        raise ValidationError({"user_id": "Enter a positive integer user ID."})
    return {"user_id": user_id, "role": _role(data.get("role"))}


def validate_membership_filter(value):
    if value == "true":
        return True
    if value == "false":
        return False
    raise ValidationError({"is_active": "Use true or false."})


def validate_membership_update(data):
    _require_fields_subset(data, {"role", "is_active"})
    if not data:
        raise ValidationError({"body": "Provide role or is_active."})

    changes = {}
    if "role" in data:
        changes["role"] = _role(data["role"])
    if "is_active" in data:
        if not isinstance(data["is_active"], bool):
            raise ValidationError({"is_active": "Enter a boolean."})
        changes["is_active"] = data["is_active"]
    return changes


def _require_fields_subset(data, allowed):
    unexpected = data.keys() - allowed
    if unexpected:
        raise ValidationError({field: "Unexpected field." for field in sorted(unexpected)})


def _text(data, field):
    value = data.get(field, "")
    if not isinstance(value, str) or "\x00" in value:
        raise ValidationError({field: "Enter valid text."})
    try:
        value.encode("utf-8")
    except UnicodeEncodeError as error:
        raise ValidationError({field: "Enter valid text."}) from error
    return value


def _role(value):
    if value not in ProjectRole.values:
        raise ValidationError({"role": "Choose LEAD, DEVELOPER, or QA."})
    return value
