from __future__ import annotations

import re

from app.models import ProductContext


class MissingTemplateValue(ValueError):
    pass


def render_template(template: str, product: ProductContext) -> str:
    values = product.template_values()
    required = re.findall(r"\{([^{}]+)\}", template)
    missing = [name for name in required if name not in values or values[name] in (None, "")]
    if missing:
        raise MissingTemplateValue("缺少模板字段: " + ", ".join(missing))
    try:
        return template.format_map(values).strip()
    except (KeyError, ValueError) as exc:
        raise MissingTemplateValue(str(exc)) from exc
