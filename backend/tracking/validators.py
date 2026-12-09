import re

from django.core.exceptions import ValidationError

from .models import RELEASE_VERSION_PATTERN, Bug, BugPriority, BugSeverity, BugStatus, Release, ReleaseStatus

REPORT_FIELDS = ("title", "description", "steps_to_reproduce", "expected_result", "actual_result")
TRIAGE_FIELDS = ("severity", "priority", "assignee_id")
ASSIGNMENT_FIELDS = ("assignee_id", "reason")
BUG_FILTERS = ("search", "status", "severity", "priority", "assignee_id", "target_release_id", "page")
RELEASE_FILTERS = ("status", "page")
WORKFLOW_TEXT_LIMIT = 10_000


def validate_bug_filters(query):
    # An empty value means "no filter", so a form that sends status= still works.
    errors = {name: "Unexpected query parameter." for name in sorted(query.keys() - set(BUG_FILTERS))}
    values = {name: query.get(name, "").strip() for name in BUG_FILTERS}
    filters = {}

    if "\x00" in values["search"]:
        errors["search"] = "Enter valid text."
    elif values["search"]:
        filters["search"] = values["search"]

    for name, choices in (("status", BugStatus), ("severity", BugSeverity), ("priority", BugPriority)):
        if values[name] and values[name] not in choices.values:
            errors[name] = f"Choose one of: {', '.join(choices.values)}."
        elif values[name]:
            filters[name] = values[name]

    for field, label in (("assignee_id", "user"), ("target_release_id", "release")):
        if values[field]:
            identifier = _positive_int(values[field])
            if identifier is None:
                errors[field] = f"Enter a positive integer {label} ID."
            else:
                filters[field] = identifier

    page = _positive_int(values["page"] or "1")
    if page is None:
        errors["page"] = "Enter a positive page number."

    if errors:
        raise ValidationError(errors)
    return filters, page


def validate_release_filters(query):
    errors = {name: "Unexpected query parameter." for name in sorted(query.keys() - set(RELEASE_FILTERS))}
    status = query.get("status", "").strip()
    if status and status not in ReleaseStatus.values:
        errors["status"] = f"Choose one of: {', '.join(ReleaseStatus.values)}."
    page = _positive_int(query.get("page", "").strip() or "1")
    if page is None:
        errors["page"] = "Enter a positive page number."

    if errors:
        raise ValidationError(errors)
    return status or None, page


def validate_trend_days(query):
    errors = {name: "Unexpected query parameter." for name in sorted(query.keys() - {"days"})}
    days = _positive_int(query.get("days", "30").strip())
    if days is None or days > 90:
        errors["days"] = "Enter a whole number from 1 to 90."
    if errors:
        raise ValidationError(errors)
    return days


def validate_event_page(query):
    errors = {name: "Unexpected query parameter." for name in sorted(query.keys() - {"page"})}
    page = _positive_int(query.get("page", "").strip() or "1")
    if page is None:
        errors["page"] = "Enter a positive page number."
    if errors:
        raise ValidationError(errors)
    return page


def _positive_int(text):
    # Bound the significant digits before parsing an untrusted query string.
    if not (text.isascii() and text.isdecimal()):
        return None
    significant_digits = text.lstrip("0")
    if not significant_digits or len(significant_digits) > 19:
        return None
    number = int(significant_digits)
    return number if _is_id(number) else None


def validate_bug_report(data):
    cleaned = _clean_report_fields(data, REPORT_FIELDS, optional_fields=("regression_of_id",))
    regression_of_id = data.get("regression_of_id")
    if regression_of_id is not None:
        if not _is_id(regression_of_id):
            raise ValidationError({"regression_of_id": "Enter a positive integer bug ID or null."})
        cleaned["regression_of_id"] = regression_of_id
    return cleaned


def validate_bug_update(data):
    if not data:
        raise ValidationError({"body": "Provide at least one report field to update."})
    return _clean_report_fields(data, [field for field in REPORT_FIELDS if field in data])


def validate_triage(data):
    errors = {field: "Unexpected field." for field in sorted(data.keys() - set(TRIAGE_FIELDS))}
    if data.get("severity") not in BugSeverity.values:
        errors["severity"] = "Choose CRITICAL, HIGH, MEDIUM or LOW."
    if data.get("priority") not in BugPriority.values:
        errors["priority"] = "Choose URGENT, HIGH, NORMAL or LOW."
    if not _is_id(data.get("assignee_id")):
        errors["assignee_id"] = "Enter a positive integer user ID."

    if errors:
        raise ValidationError(errors)
    return {"severity": data["severity"], "priority": data["priority"], "assignee_id": data["assignee_id"]}


def validate_assignment(data):
    errors = {field: "Unexpected field." for field in sorted(data.keys() - set(ASSIGNMENT_FIELDS))}
    if not _is_id(data.get("assignee_id")):
        errors["assignee_id"] = "Enter a positive integer user ID."
    reason = data.get("reason", "")
    if not isinstance(reason, str) or "\x00" in reason:
        errors["reason"] = "Enter valid text."

    if errors:
        raise ValidationError(errors)
    return {"assignee_id": data["assignee_id"], "reason": reason.strip()}


def validate_release_creation(data):
    errors = {field: "Unexpected field." for field in sorted(data.keys() - {"version", "description"})}
    version = data.get("version")
    version_limit = Release._meta.get_field("version").max_length
    if not isinstance(version, str):
        errors["version"] = "Enter a version in major.minor.patch format."
    else:
        version = version.strip()
        if len(version) > version_limit or not re.fullmatch(RELEASE_VERSION_PATTERN, version):
            errors["version"] = "Enter a version in major.minor.patch format."

    description = data.get("description", "")
    if not isinstance(description, str) or "\x00" in description:
        errors["description"] = "Enter valid text."
    else:
        description = description.strip()
        if len(description) > WORKFLOW_TEXT_LIMIT:
            errors["description"] = f"Ensure this value has at most {WORKFLOW_TEXT_LIMIT} characters."

    if errors:
        raise ValidationError(errors)
    return {"version": version, "description": description}


def validate_target_release(data):
    cleaned, errors = _clean_workflow_fields(data, ("reason",), other_fields=("target_release_id",))
    target_release_id = data.get("target_release_id")
    if "target_release_id" not in data:
        errors["target_release_id"] = "This field is required."
    elif target_release_id is not None and not _is_id(target_release_id):
        errors["target_release_id"] = "Enter a positive integer release ID or null."

    if errors:
        raise ValidationError(errors)
    return {**cleaned, "target_release_id": target_release_id}


def validate_fix_submission(data):
    cleaned, errors = _clean_workflow_fields(data, ("fix_summary", "verification_instructions"))
    if errors:
        raise ValidationError(errors)
    return cleaned


def validate_fix_verification(data):
    cleaned, errors = _clean_workflow_fields(data, ("notes",), other_fields=("result", "fix_attempt"))
    result = data.get("result")
    if result not in ("PASS", "FAIL"):
        errors["result"] = "Choose PASS or FAIL."

    attempt = data.get("fix_attempt")
    if type(attempt) is not int or not 0 < attempt < 2**31:
        errors["fix_attempt"] = "Enter a positive fix attempt number."

    if errors:
        raise ValidationError(errors)
    return {**cleaned, "result": result, "fix_attempt": attempt}


def validate_reopen(data):
    cleaned, errors = _clean_workflow_fields(data, ("reason",), other_fields=("assignee_id",))
    if "assignee_id" in data:
        if not _is_id(data["assignee_id"]):
            errors["assignee_id"] = "Enter a positive integer user ID."
        else:
            cleaned["assignee_id"] = data["assignee_id"]

    if errors:
        raise ValidationError(errors)
    return cleaned


def validate_comment(data):
    cleaned, errors = _clean_workflow_fields(data, ("body",))
    if errors:
        raise ValidationError(errors)
    return cleaned


def _clean_workflow_fields(data, text_fields, *, other_fields=()):
    errors = {field: "Unexpected field." for field in sorted(data.keys() - {*text_fields, *other_fields})}
    cleaned = {}
    for field in text_fields:
        message = _text_error(data.get(field), max_length=WORKFLOW_TEXT_LIMIT)
        if message:
            errors[field] = message
        else:
            cleaned[field] = data[field].strip()
    return cleaned, errors


def _is_id(value):
    return type(value) is int and 0 < value < 2**63


def _clean_report_fields(data, fields, *, optional_fields=()):
    # Status, reporter and assignment have their own operations, so any other key is rejected.
    accepted_fields = {*REPORT_FIELDS, *optional_fields}
    errors = {field: "Unexpected field." for field in sorted(data.keys() - accepted_fields)}
    cleaned = {}
    for field in fields:
        message = _text_error(data.get(field), max_length=Bug._meta.get_field(field).max_length)
        if message:
            errors[field] = message
        else:
            cleaned[field] = data[field].strip()

    if errors:
        raise ValidationError(errors)
    return cleaned


def _text_error(value, *, max_length):
    if value is None:
        return "This field is required."
    if not isinstance(value, str) or "\x00" in value:
        return "Enter valid text."
    if not value.strip():
        return "This field cannot be blank."
    if max_length and len(value.strip()) > max_length:
        return f"Ensure this value has at most {max_length} characters."
    return None
