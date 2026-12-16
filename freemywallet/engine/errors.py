"""Input errors that the interface can translate.

Every problem with user input is an *issue*: a dict with a ``code`` and the
parameters the message needs (``{"code": "not_cents", "field": "amount"}``).
The API sends the issues as they are, and the UI turns each code into a
sentence in its own language (``errors.v.<code>`` in ``locales/*.json``).

The English text below is only for people reading the API directly and for
the exception's ``str()``; the UI never shows it.

Two parameters have a fixed meaning:

- ``field``: the path of the bad value, such as ``debts[1].amount``. The UI
  turns it into a readable label.
- ``where``: the record the problem belongs to, such as ``transactions[3]``
  in a backup file. It is added in front of the message.
"""

from __future__ import annotations

from typing import Any

MESSAGES: dict[str, str] = {
    # Shape of a value.
    "not_integer": "{field} must be an integer",
    "not_cents": "{field} must be an integer number of cents",
    "too_small": "{field} must be >= {minimum}",
    "too_large": "{field} must be at most {maximum}",
    "too_long": "{field} must have at most {maximum} characters",
    "out_of_range": "{field} must be between {minimum} and {maximum}",
    "out_of_range_business_day": "{field} must be between {minimum} and {maximum} for a business-day rule",
    "not_text": "{field} must be a string",
    "empty": "{field} must not be empty",
    "not_bool": "{field} must be true or false",
    "not_object": "{field} must be an object",
    "not_list": "{field} must be a list",
    "not_month": "{field} must be a month in the format YYYY-MM",
    "not_date": "{field} must be a date in the format YYYY-MM-DD",
    "not_one_of": "{field} must be one of {options}",
    "zero": "{field} must not be zero",
    "required": "{field} is required",
    "invalid_value": "{field} is not valid",
    "currency": "{field} must be a 3-letter ISO 4217 code (e.g. BRL, USD)",
    # Plan rules.
    "duplicate_debt_id": "duplicate debt id: {value}",
    "duplicate_debt_name": "duplicate debt name: {value}",
    "duplicate_fixed_id": "duplicate fixed expense id: {value}",
    "duplicate_fixed_name": "duplicate fixed expense name: {value}",
    "duplicate_category_name": "duplicate category name: {value}",
    "unknown_priority_debt": "priority refers to unknown debt id: {value}",
    "invalid_rename": "invalid category rename: {old} -> {new}",
    # Transaction rules.
    "months_sum": "months must add up to amount + discount",
    "unknown_debt": "unknown debt: {value}",
    "needs_installments_debt": "{type} needs an installments debt",
    "needs_lump_sum_debt": "{type} needs a lump_sum debt",
    "unknown_fixed_expense": "unknown fixed expense: {value}",
    "unknown_category": "unknown category: {value}",
    # AI check-ins.
    "response_empty": "the response is empty",
    "response_too_long": "the response is too long (more than {maximum} characters)",
    "nothing_to_apply": "this check-in has nothing to apply (state: {state})",
    "no_change_chosen": "choose at least one change",
    "unknown_change": "unknown change: {value}",
    "checkin_closed": "this check-in is already closed",
    "checkin_without_response": "this check-in has no response yet",
    # Plans written by an AI.
    "plan_json_missing": "no JSON block was found in the answer",
    "plan_json_several": "the answer has more than one JSON block",
    "plan_json_invalid": "the JSON is not valid (line {line}, column {column})",
    "plan_json_version": "unsupported schema_version: {value}",
    "month_before_start": "{field}: the plan starts in {month}; leave out months already past",
    # Backup files.
    "not_backup": "this is not a FreeMyWallet backup file",
    "backup_version": "unsupported backup version: {value}",
    "repeated_id": "{field}: repeated id",
    "repeated_version": "{field}: repeated id or version number",
    "several_active_plans": "{field}: more than one active plan",
    "no_such_plan": "{field}: no such plan",
    "plans_without_version": "plans without any version: {value}",
    "backup_inconsistent": "the backup is inconsistent: {value}",
}


def render(issue: dict[str, Any]) -> str:
    """The English sentence for one issue."""
    params = {k: v for k, v in issue.items() if k not in ("code", "where")}
    text = MESSAGES.get(issue["code"], issue["code"]).format_map(_Missing(params))
    return f"{issue['where']}: {text}" if issue.get("where") else text


class _Missing(dict):
    def __missing__(self, key: str) -> str:
        return "{" + key + "}"


class InputError(ValueError):
    """Bad input, described by one or more translatable issues.

    ``InputError("not_cents", field="amount")`` makes one issue;
    ``InputError.of(issues)`` wraps several. It is a ``ValueError``, so code
    that only cares that the input was rejected keeps working.
    """

    def __init__(self, code: str, /, **params: Any) -> None:
        self.issues: list[dict[str, Any]] = [{"code": code, **params}]
        super().__init__(render(self.issues[0]))

    @classmethod
    def of(cls, issues: list[dict[str, Any]]) -> InputError:
        error = cls.__new__(cls)
        error.issues = [dict(i) for i in issues]
        ValueError.__init__(error, "; ".join(render(i) for i in error.issues))
        return error

    def inside(self, where: str) -> InputError:
        """The same issues, marked as belonging to the record ``where``
        (for example ``transactions[3]`` of a backup)."""
        return InputError.of(
            [{**i, "where": f"{where}.{i['where']}" if i.get("where") else where} for i in self.issues]
        )
