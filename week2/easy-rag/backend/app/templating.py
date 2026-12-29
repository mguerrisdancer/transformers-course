import re


PLACEHOLDER_PATTERN = re.compile(r"\{context\}|\{user_input\}")


def fill_template(template: str, context: str, user_input: str) -> str:
    if "{context}" not in template:
        raise ValueError("Template must contain {context}.")
    if "{user_input}" not in template:
        raise ValueError("Template must contain {user_input}.")

    replacements = {
        "{context}": context,
        "{user_input}": user_input,
    }
    return PLACEHOLDER_PATTERN.sub(lambda match: replacements[match.group(0)], template)
