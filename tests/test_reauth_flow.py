"""Static contract guard for the Feelloo reauthentication flow.

Runs with stdlib only (ast, json, pathlib, sys) — no Home Assistant
install, no pytest, no network, no import of the component. The config
flow is parsed with ast.parse and both translation files with json.load.

Exit 0 when the contract holds, exit 1 with actionable messages when any
of these regressions is detected:
  - either async reauth method is removed or changed to synchronous;
  - async_step_reauth no longer awaits async_step_reauth_confirm;
  - the confirmation no longer resolves self._get_reauth_entry() or no
    longer awaits _async_test_credentials with the stored email and the
    submitted password;
  - success no longer calls and returns self.async_update_and_abort with a
    CONF_PASSWORD data_updates entry, awaits it (it is a synchronous
    @callback returning a result dict, not a coroutine), or goes back to
    async_update_reload_and_abort (double reload with the update listener);
  - the fallback async_schedule_reload is removed, no longer guarded by
    `if not reauth_entry.update_listeners or not password_changed:`, or
    `password_changed` is not computed from the stored and submitted
    password before the update call;
  - either method creates an entry;
  - the form loses the reauth_confirm step id, its required password-only
    input, its errors, or its email description placeholder;
  - either locale loses a required key or its {email} placeholder.

Also compatible with pytest if available.

Usage: python3 tests/test_reauth_flow.py  (from repo root)
"""

from __future__ import annotations

import ast
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
COMPONENT_DIR = ROOT / "custom_components" / "feelloo"
CONFIG_FLOW = COMPONENT_DIR / "config_flow.py"
TRANSLATION_DIR = COMPONENT_DIR / "translations"
LOCALES = ("en", "fr")

FLOW_CLASS = "FeellooConfigFlow"
STEP_REAUTH = "async_step_reauth"
STEP_CONFIRM = "async_step_reauth_confirm"
STEP_ID = "reauth_confirm"

CONF_EMAIL = "CONF_EMAIL"
CONF_PASSWORD = "CONF_PASSWORD"
PLACEHOLDER = "{email}"

REQUIRED_STEP_TEXT_KEYS = ("title", "description")
REQUIRED_STEP_DATA_KEYS = ("password",)
REQUIRED_ERROR_KEYS = ("invalid_auth", "cannot_connect")


# --- small AST helpers -----------------------------------------------------


def _is_name(node: ast.AST | None, name: str) -> bool:
    return isinstance(node, ast.Name) and node.id == name


def _is_attr(node: ast.AST | None, attr: str, owner: str | None = None) -> bool:
    """True for `<owner>.<attr>` (any owner when owner is None)."""
    return (
        isinstance(node, ast.Attribute)
        and node.attr == attr
        and (owner is None or _is_name(node.value, owner))
    )


def _is_call(node: ast.AST | None, func_attr: str, owner: str | None = None) -> bool:
    """True for a call to `<owner>.<func_attr>(...)` or bare `<func_attr>(...)`."""
    return isinstance(node, ast.Call) and (
        _is_attr(node.func, func_attr, owner)
        or (owner is None and _is_name(node.func, func_attr))
    )


def _kw(call: ast.Call, name: str) -> ast.AST | None:
    for keyword in call.keywords:
        if keyword.arg == name:
            return keyword.value
    return None


def _plain_calls(node: ast.AST, func_attr: str, owner: str | None = None) -> list[ast.Call]:
    """Every (awaited or not) call to the given function inside node."""
    return [
        sub
        for sub in ast.walk(node)
        if _is_call(sub, func_attr, owner)
    ]


def _assigned_from(node: ast.AST, matcher) -> tuple[str, ast.expr] | None:
    """First `name = <expr>` assignment inside node (nested statements included)."""
    matches = [
        (stmt.lineno, stmt)
        for stmt in ast.walk(node)
        if isinstance(stmt, ast.Assign)
        and len(stmt.targets) == 1
        and isinstance(stmt.targets[0], ast.Name)
        and matcher(stmt.value)
    ]
    if not matches:
        return None
    stmt = min(matches, key=lambda item: item[0])[1]
    return stmt.targets[0].id, stmt.value


def _subscript_of(container: str, key: str):
    """Match `<container>[key]` (Attribute or Name container)."""
    def _match(value: ast.expr) -> bool:
        return (
            isinstance(value, ast.Subscript)
            and _is_name(value.slice, key)
            and (
                _is_name(value.value, container)
                or (isinstance(value.value, ast.Attribute) and value.value.attr == container)
            )
        )
    return _match


# --- config flow checks ------------------------------------------------------


def _find_flow_class(tree: ast.Module) -> ast.ClassDef | None:
    for node in tree.body:
        if isinstance(node, ast.ClassDef) and node.name == FLOW_CLASS:
            return node
    return None


def _find_method(cls: ast.ClassDef, name: str) -> ast.FunctionDef | None:
    for node in cls.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == name:
            return node
    return None


def _check_methods(cls: ast.ClassDef, violations: list[str]) -> None:
    methods: dict[str, ast.AsyncFunctionDef] = {}
    for name in (STEP_REAUTH, STEP_CONFIRM):
        method = _find_method(cls, name)
        if method is None:
            violations.append(
                f"{CONFIG_FLOW.relative_to(ROOT)}: {FLOW_CLASS}.{name} is missing "
                f"(ConfigEntryAuthFailed needs a reauth flow)"
            )
            continue
        if not isinstance(method, ast.AsyncFunctionDef):
            violations.append(
                f"{CONFIG_FLOW.relative_to(ROOT)}:{method.lineno}: {FLOW_CLASS}.{name} "
                f"is not async (must be `async def`)"
            )
            continue
        methods[name] = method

    reauth = methods.get(STEP_REAUTH)
    confirm = methods.get(STEP_CONFIRM)

    # 2. reauth awaits a call to self.async_step_reauth_confirm().
    if reauth is not None:
        delegated = any(
            isinstance(sub, ast.Await) and _is_call(sub.value, STEP_CONFIRM, "self")
            for sub in ast.walk(reauth)
        )
        if not delegated:
            violations.append(
                f"{CONFIG_FLOW.relative_to(ROOT)}:{reauth.lineno}: {FLOW_CLASS}.{STEP_REAUTH} "
                f"must await self.{STEP_CONFIRM}()"
            )

    if confirm is None:
        return

    # 4b. No entry creation in either reauth method.
    for name, method in methods.items():
        for call in _plain_calls(method, "async_create_entry"):
            violations.append(
                f"{CONFIG_FLOW.relative_to(ROOT)}:{call.lineno}: {FLOW_CLASS}.{name} "
                f"calls async_create_entry — reauth must update the existing entry, "
                f"never create one"
            )

    # 3a. Resolve the context-linked entry with self._get_reauth_entry().
    entry = _assigned_from(
        confirm,
        lambda value: _is_call(value, "_get_reauth_entry", "self"),
    )
    if entry is None:
        violations.append(
            f"{CONFIG_FLOW.relative_to(ROOT)}:{confirm.lineno}: {FLOW_CLASS}.{STEP_CONFIRM} "
            f"must assign the result of self._get_reauth_entry()"
        )
        return
    entry_var, _ = entry

    # 3b. Read the configured email from that entry's data.
    email = _assigned_from(
        confirm,
        _subscript_of("data", CONF_EMAIL),
    )
    if email is None or not (
        isinstance(email[1], ast.Subscript)
        and _is_attr(email[1].value, "data", entry_var)
    ):
        violations.append(
            f"{CONFIG_FLOW.relative_to(ROOT)}:{confirm.lineno}: {FLOW_CLASS}.{STEP_CONFIRM} "
            f"must read the configured email from {entry_var}.data[{CONF_EMAIL}]"
        )
        return
    email_var, _ = email

    # 3c. The submitted password: `password = user_input[CONF_PASSWORD]`
    #     (used by name) or the subscript itself (used inline).
    submitted = _assigned_from(confirm, _subscript_of("user_input", CONF_PASSWORD))
    password_var = submitted[0] if submitted else None

    def _is_password(node: ast.AST | None) -> bool:
        if password_var is not None and _is_name(node, password_var):
            return True
        return isinstance(node, ast.Subscript) and _subscript_of(
            "user_input", CONF_PASSWORD
        )(node)

    # 3d. Await _async_test_credentials(self.hass, configured_email, submitted_password).
    tested = [
        sub.value
        for sub in ast.walk(confirm)
        if isinstance(sub, ast.Await)
        and _is_call(sub.value, "_async_test_credentials")
    ]
    if not tested:
        violations.append(
            f"{CONFIG_FLOW.relative_to(ROOT)}:{confirm.lineno}: {FLOW_CLASS}.{STEP_CONFIRM} "
            f"must await _async_test_credentials(...) before persisting a password"
        )
    for call in tested:
        args = call.args
        if (
            len(args) != 3
            or not _is_attr(args[0], "hass", "self")
            or not _is_name(args[1], email_var)
            or not _is_password(args[2])
        ):
            violations.append(
                f"{CONFIG_FLOW.relative_to(ROOT)}:{getattr(call, 'lineno', 0)}: "
                f"_async_test_credentials must be called with "
                f"(self.hass, configured email, submitted password)"
            )

    # 4a. Success path: self.async_update_and_abort(reauth_entry,
    #       data_updates={CONF_PASSWORD: password}), returned without await.
    # Both update helpers are synchronous @callback functions returning a
    # result dict: awaiting them raises TypeError at runtime.
    for helper in ("async_update_and_abort", "async_update_reload_and_abort"):
        for sub in ast.walk(confirm):
            if isinstance(sub, ast.Await) and _is_call(sub.value, helper, "self"):
                violations.append(
                    f"{CONFIG_FLOW.relative_to(ROOT)}:{sub.value.lineno}: "
                    f"await self.{helper}(...) is wrong: it is a synchronous "
                    f"@callback returning a result dict, not a coroutine "
                    f"— do not await it"
                )
    # async_update_reload_and_abort would reload twice (the entry's update
    # listener plus the helper) and logs a report_usage diagnostic.
    for sub in ast.walk(confirm):
        if _is_call(sub, "async_update_reload_and_abort", "self"):
            violations.append(
                f"{CONFIG_FLOW.relative_to(ROOT)}:{sub.lineno}: "
                f"async_update_reload_and_abort must not be used in reauth: the "
                f"entry's update listener already reloads it "
                f"(use self.async_update_and_abort(...))"
            )
    updates = [
        sub for sub in ast.walk(confirm) if _is_call(sub, "async_update_and_abort", "self")
    ]
    if not updates:
        violations.append(
            f"{CONFIG_FLOW.relative_to(ROOT)}:{confirm.lineno}: {FLOW_CLASS}.{STEP_CONFIRM} "
            f"must call self.async_update_and_abort({entry_var}, "
            f"data_updates={{...}}) on success"
        )
    for call in updates:
        problem = None
        data_updates = _kw(call, "data_updates")
        if not call.args or not _is_name(call.args[0], entry_var):
            problem = f"its first argument must be the entry {entry_var} from _get_reauth_entry()"
        elif not isinstance(data_updates, ast.Dict):
            problem = "it must pass data_updates={...} (merge), not replacement data"
        else:
            keys = [k for k in data_updates.keys if _is_name(k, CONF_PASSWORD)]
            if not keys:
                problem = f"data_updates must contain the {CONF_PASSWORD} key"
            else:
                index = data_updates.keys.index(keys[0])
                if not _is_password(data_updates.values[index]):
                    problem = (
                        f"data_updates[{CONF_PASSWORD}] must be the validated "
                        f"submitted password"
                    )
        if _kw(call, "data") is not None:
            problem = (problem + "; " if problem else "") + (
                "it must not pass replacement `data` (would drop email and other keys)"
            )
        if problem:
            violations.append(
                f"{CONFIG_FLOW.relative_to(ROOT)}:{getattr(call, 'lineno', 0)}: "
                f"async_update_and_abort: {problem}"
            )

    # The update result must reach the caller: either
    # `return self.async_update_and_abort(...)` or `result = ...; return result`.
    result_names = {
        stmt.targets[0].id
        for stmt in ast.walk(confirm)
        if isinstance(stmt, ast.Assign)
        and len(stmt.targets) == 1
        and isinstance(stmt.targets[0], ast.Name)
        and _is_call(stmt.value, "async_update_and_abort", "self")
    }
    returned = any(
        isinstance(stmt, ast.Return)
        and (
            any(stmt.value is call for call in updates)
            or (isinstance(stmt.value, ast.Name) and stmt.value.id in result_names)
        )
        for stmt in ast.walk(confirm)
    )
    if updates and not returned:
        violations.append(
            f"{CONFIG_FLOW.relative_to(ROOT)}:{confirm.lineno}: {FLOW_CLASS}.{STEP_CONFIRM} "
            f"must return the result of self.async_update_and_abort(...)"
        )

    # 4c. Reload fallback. The entry's update listener (registered in
    # async_setup) reloads the entry only when a real credential change is
    # saved: upstream async_update_entry returns early without notifying
    # listeners when nothing changed. A manual
    # self.hass.config_entries.async_schedule_reload(...) is therefore needed
    # when no listener is registered OR the password did not change, and it
    # must sit inside `if not <entry>.update_listeners or not <changed>:`.
    # A listener check alone leaves an unchanged password unreloaded; no
    # guard at all reloads twice on a real change.
    def _is_schedule_reload(node: ast.AST) -> bool:
        return (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "async_schedule_reload"
            and isinstance(node.func.value, ast.Attribute)
            and node.func.value.attr == "config_entries"
            and _is_attr(node.func.value.value, "hass", "self")
        )

    reloads = [sub for sub in ast.walk(confirm) if _is_schedule_reload(sub)]
    if not reloads:
        violations.append(
            f"{CONFIG_FLOW.relative_to(ROOT)}:{confirm.lineno}: {FLOW_CLASS}.{STEP_CONFIRM} "
            f"must keep a fallback self.hass.config_entries.async_schedule_reload("
            f"{entry_var}.entry_id) for entries without an update listener or "
            f"with an unchanged password"
        )

    # <changed> = <entry>.data[CONF_PASSWORD] != <submitted password>, either
    # operand order, assigned before the update call.
    def _is_stored_password(node: ast.AST | None) -> bool:
        return (
            isinstance(node, ast.Subscript)
            and _is_name(node.slice, CONF_PASSWORD)
            and _is_attr(node.value, "data", entry_var)
        )

    changed_assigns: list[tuple[int, str]] = []
    for stmt in ast.walk(confirm):
        if not (
            isinstance(stmt, ast.Assign)
            and len(stmt.targets) == 1
            and isinstance(stmt.targets[0], ast.Name)
            and isinstance(stmt.value, ast.Compare)
            and len(stmt.value.ops) == 1
            and isinstance(stmt.value.ops[0], ast.NotEq)
            and len(stmt.value.comparators) == 1
        ):
            continue
        left, right = stmt.value.left, stmt.value.comparators[0]
        if (_is_stored_password(left) and _is_password(right)) or (
            _is_password(left) and _is_stored_password(right)
        ):
            changed_assigns.append((stmt.lineno, stmt.targets[0].id))

    changed_name = ""
    if not changed_assigns:
        violations.append(
            f"{CONFIG_FLOW.relative_to(ROOT)}:{confirm.lineno}: {FLOW_CLASS}.{STEP_CONFIRM} "
            f"must compute `<changed> = {entry_var}.data[{CONF_PASSWORD}] != "
            f"<password>` before the update call (the update listener is not "
            f"notified when the stored password is unchanged)"
        )
    else:
        changed_line, changed_name = min(changed_assigns)
        if updates and changed_line > min(call.lineno for call in updates):
            violations.append(
                f"{CONFIG_FLOW.relative_to(ROOT)}:{changed_line}: `{changed_name}` "
                f"must be computed before self.async_update_and_abort(...) "
                f"(line {min(call.lineno for call in updates)}): the stored "
                f"password must be compared with the submitted one first"
            )

    def _is_not(node: ast.AST | None, matcher) -> bool:
        return (
            isinstance(node, ast.UnaryOp)
            and isinstance(node.op, ast.Not)
            and matcher(node.operand)
        )

    def _is_guard_test(node: ast.AST | None) -> bool:
        # `not <entry>.update_listeners or not <changed>`, either operand order.
        if not (isinstance(node, ast.BoolOp) and isinstance(node.op, ast.Or)):
            return False
        listener_side = any(
            _is_not(value, lambda inner: _is_attr(inner, "update_listeners", entry_var))
            for value in node.values
        )
        changed_side = any(
            _is_not(value, lambda inner: _is_name(inner, changed_name))
            for value in node.values
        )
        return listener_side and changed_side

    for call in reloads:
        guarded = any(
            isinstance(node, ast.If)
            and _is_guard_test(node.test)
            and any(inner is call for stmt in node.body for inner in ast.walk(stmt))
            for node in ast.walk(confirm)
        )
        if not guarded:
            violations.append(
                f"{CONFIG_FLOW.relative_to(ROOT)}:{call.lineno}: async_schedule_reload "
                f"must be guarded by `if not {entry_var}.update_listeners or "
                f"not {changed_name or '<changed>'}:` — a listener check alone "
                f"never reloads an unchanged password (the listener is not "
                f"notified), and no guard double-reloads a real change"
            )
        if not call.args or not _is_attr(call.args[0], "entry_id", entry_var):
            violations.append(
                f"{CONFIG_FLOW.relative_to(ROOT)}:{call.lineno}: async_schedule_reload "
                f"must be given {entry_var}.entry_id"
            )

    # 5. The form: literal step id, required password-only schema,
    #    errors, and the email description placeholder.
    forms = [
        call for call in _plain_calls(confirm, "async_show_form", "self")
    ]
    if not forms:
        violations.append(
            f"{CONFIG_FLOW.relative_to(ROOT)}:{confirm.lineno}: {FLOW_CLASS}.{STEP_CONFIRM} "
            f"must show a form with self.async_show_form(...)"
        )
    for form in forms:
        step_id = _kw(form, "step_id")
        if not (isinstance(step_id, ast.Constant) and step_id.value == STEP_ID):
            violations.append(
                f"{CONFIG_FLOW.relative_to(ROOT)}:{form.lineno}: async_show_form must use "
                f"the literal step_id=\"{STEP_ID}\""
            )
        if _kw(form, "errors") is None:
            violations.append(
                f"{CONFIG_FLOW.relative_to(ROOT)}:{form.lineno}: async_show_form must pass "
                f"errors= so failed attempts show a translated error"
            )
        placeholders = _kw(form, "description_placeholders")
        if not (
            isinstance(placeholders, ast.Dict)
            and any(
                _is_name(k, CONF_EMAIL) and _is_name(v, email_var)
                for k, v in zip(placeholders.keys, placeholders.values)
            )
        ):
            violations.append(
                f"{CONFIG_FLOW.relative_to(ROOT)}:{form.lineno}: async_show_form must pass "
                f"description_placeholders={{{CONF_EMAIL}: {email_var}}}"
            )
        schema = _kw(form, "data_schema")
        if not (
            isinstance(schema, ast.Call)
            and _is_attr(schema.func, "Schema", "vol")
            and schema.args
            and isinstance(schema.args[0], ast.Dict)
        ):
            violations.append(
                f"{CONFIG_FLOW.relative_to(ROOT)}:{form.lineno}: async_show_form must pass "
                f"data_schema=vol.Schema({{...}})"
            )
            continue
        fields = schema.args[0]
        for key_node in fields.keys:
            if not (isinstance(key_node, ast.Call) and _is_attr(key_node.func, "Required", "vol")):
                violations.append(
                    f"{CONFIG_FLOW.relative_to(ROOT)}:{form.lineno}: reauth schema field "
                    f"`{ast.unparse(key_node) if key_node is not None else '?'}' must be a "
                    f"vol.Required(...) marker"
                )
                continue
            if not key_node.args or not _is_name(key_node.args[0], CONF_PASSWORD):
                violations.append(
                    f"{CONFIG_FLOW.relative_to(ROOT)}:{form.lineno}: reauth schema must ask "
                    f"only for {CONF_PASSWORD}, found {ast.unparse(key_node)}"
                )
            if _kw(key_node, "default") is not None:
                violations.append(
                    f"{CONFIG_FLOW.relative_to(ROOT)}:{form.lineno}: the {CONF_PASSWORD} field "
                    f"must not declare a default (no pre-filled password)"
                )
        for sub in ast.walk(fields):
            if isinstance(sub, ast.Call) and _is_attr(sub.func, "Optional", "vol"):
                violations.append(
                    f"{CONFIG_FLOW.relative_to(ROOT)}:{sub.lineno}: reauth schema must not "
                    f"contain vol.Optional fields (password-only, required)"
                )
        if any(isinstance(n, ast.Name) and n.id == CONF_EMAIL for n in ast.walk(fields)):
            violations.append(
                f"{CONFIG_FLOW.relative_to(ROOT)}:{fields.lineno}: reauth schema must not "
                f"contain an email field (the configured email is reused)"
            )


def check_config_flow(violations: list[str]) -> None:
    """Structural checks on config_flow.py (plan.md §1 items 1-5)."""
    tree = ast.parse(CONFIG_FLOW.read_text(encoding="utf-8"), filename=str(CONFIG_FLOW))
    cls = _find_flow_class(tree)
    if cls is None:
        violations.append(f"{CONFIG_FLOW.relative_to(ROOT)}: class {FLOW_CLASS} not found")
        return
    _check_methods(cls, violations)


# --- translation checks -----------------------------------------------------


def check_translations(violations: list[str]) -> None:
    """JSON checks on both locale files (plan.md §1 item 6)."""
    feature_keys: dict[str, set[str]] = {}
    for locale in LOCALES:
        path = TRANSLATION_DIR / f"{locale}.json"
        rel = path.relative_to(ROOT)
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            violations.append(f"{rel}: translation file is missing")
            continue
        except json.JSONDecodeError as err:
            violations.append(f"{rel}: invalid JSON ({err})")
            continue

        config = data.get("config")
        if not isinstance(config, dict):
            violations.append(f"{rel}: missing `config` section")
            continue
        step = config.get("step", {}).get(STEP_ID)
        if not isinstance(step, dict):
            violations.append(
                f"{rel}: missing config.step.{STEP_ID} (reauth form title/description/data)"
            )
        else:
            for key in REQUIRED_STEP_TEXT_KEYS:
                if not isinstance(step.get(key), str) or not step[key].strip():
                    violations.append(
                        f"{rel}: config.step.{STEP_ID}.{key} must be a non-empty string"
                    )
            description = step.get("description")
            if isinstance(description, str):
                count = description.count(PLACEHOLDER)
                if count != 1:
                    violations.append(
                        f"{rel}: config.step.{STEP_ID}.description must contain "
                        f"`{PLACEHOLDER}` exactly once (found {count})"
                    )
                if "{password}" in description:
                    violations.append(
                        f"{rel}: config.step.{STEP_ID}.description must not contain "
                        f"a password placeholder"
                    )
            step_data = step.get("data")
            if not isinstance(step_data, dict):
                violations.append(f"{rel}: missing config.step.{STEP_ID}.data")
            else:
                for key in REQUIRED_STEP_DATA_KEYS:
                    value = step_data.get(key)
                    if not isinstance(value, str) or not value.strip():
                        violations.append(
                            f"{rel}: config.step.{STEP_ID}.data.{key} must be a "
                            f"non-empty string"
                        )
                if "email" in step_data:
                    violations.append(
                        f"{rel}: config.step.{STEP_ID}.data must not define an email "
                        f"field label (reauth asks only for the password)"
                    )
            feature_keys[locale] = set(step)

        errors = config.get("error")
        if not isinstance(errors, dict):
            violations.append(f"{rel}: missing config.error section")
        else:
            for key in REQUIRED_ERROR_KEYS:
                value = errors.get(key)
                if not isinstance(value, str) or not value.strip():
                    violations.append(
                        f"{rel}: config.error.{key} must be a non-empty string"
                    )

    if len(feature_keys) == len(LOCALES) and len({frozenset(k) for k in feature_keys.values()}) != 1:
        detail = ", ".join(f"{loc}={sorted(keys)}" for loc, keys in feature_keys.items())
        violations.append(
            f"translations/en.json, fr.json: config.step.{STEP_ID} key sets differ ({detail})"
        )


def find_violations() -> list[str]:
    """Return a human-readable message for every contract violation."""
    violations: list[str] = []
    check_config_flow(violations)
    check_translations(violations)
    return violations


def test_reauth_flow_contract() -> None:
    assert not find_violations(), "Reauth flow contract violations:\n" + "\n".join(
        find_violations()
    )


if __name__ == "__main__":
    problems = find_violations()
    if problems:
        print(f"FAIL: {len(problems)} reauth flow contract violation(s) detected:")
        for problem in problems:
            print(f"  {problem}")
        sys.exit(1)
    print("OK: Feelloo reauth flow contract holds (config_flow.py, en.json, fr.json)")
