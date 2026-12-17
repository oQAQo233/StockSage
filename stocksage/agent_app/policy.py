"""Small strict JSON-schema subset used by the controlled tool registry."""


class PolicyError(ValueError):
    pass


def validate(value, schema):
    kind = schema.get("type")
    if isinstance(kind,list):
        for option in kind:
            try:
                validate(value,{**schema,"type":option})
                return
            except PolicyError:
                continue
        raise PolicyError("Tool argument type mismatch")
    valid = {"object": lambda:isinstance(value, dict), "array": lambda:isinstance(value, list),
             "string": lambda:isinstance(value, str), "integer": lambda:type(value) is int,
             "boolean": lambda:type(value) is bool, "null":lambda:value is None}
    if kind not in valid or not valid[kind]():
        raise PolicyError("Tool argument type mismatch")
    if "enum" in schema and value not in schema["enum"]:
        raise PolicyError("Tool argument outside enum")
    if kind == "object":
        props = schema.get("properties", {})
        if set(value) - set(props) or set(schema.get("required", [])) - set(value):
            raise PolicyError("Unknown or missing tool arguments")
        for key, item in value.items():
            validate(item, props[key])
    elif kind == "array":
        if len(value) > schema.get("maxItems", 30):
            raise PolicyError("Tool argument array exceeds limit")
        for item in value:
            validate(item, schema["items"])
    elif kind == "string" and len(value) > schema.get("maxLength", 1000):
        raise PolicyError("Tool argument string exceeds limit")
    elif kind == "integer" and not schema.get("minimum", 0) <= value <= schema.get("maximum", 10000):
        raise PolicyError("Tool argument outside bounds")


class ToolRegistry:
    def __init__(self, repo):
        self.repo, self.entries = repo, {}

    def register(self, name, description, parameters, handler):
        if name in self.entries:
            raise PolicyError("Duplicate tool")
        self.entries[name] = dict(description=description, parameters=parameters, handler=handler)

    def schemas(self):
        return [dict(type="function", function=dict(name=name, description=entry["description"], parameters=entry["parameters"]))
                for name,entry in self.entries.items()]

    def execute(self, name, arguments, session):
        try:
            if name not in self.entries:
                raise PolicyError("Unknown tool")
            entry = self.entries[name]
            validate(arguments, entry["parameters"])
            value = entry["handler"](session, **arguments)
            result = dict(ok=True, result=value)
        except Exception as error:
            # Provider error bodies and model text never become executable instructions/logged secrets.
            result = dict(ok=False, error=type(error).__name__, detail=str(error)[:180] if isinstance(error, PolicyError) else "Tool failed; inspect local coverage/configuration")
        self.repo.log("tool", dict(name=name, arguments=arguments, outcome=result), session["id"])
        return result
