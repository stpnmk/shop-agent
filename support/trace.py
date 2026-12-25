"""No raw messages, free-form model arguments or approval tokens are logged."""

import time
import uuid
from dataclasses import dataclass, field

from pydantic_ai.usage import RunUsage


@dataclass
class Trace:
    started: float = field(default_factory=time.monotonic)
    steps: list = field(default_factory=list)
    usage: RunUsage = field(default_factory=RunUsage)

    def add(self, name, args, result):
        self.steps.append(
            {"step": len(self.steps) + 1, "name": name, "args": args, "result": result}
        )

    def finish(self, stop):
        u = self.usage
        missing = stop == "provider_error" or (
            u.requests and not (u.input_tokens and u.output_tokens)
        )
        return {
            "run_id": uuid.uuid4().hex,
            "steps": self.steps,
            "requests": u.requests,
            "input_tokens": None if missing else u.input_tokens,
            "output_tokens": None if missing else u.output_tokens,
            "elapsed_ms": round((time.monotonic() - self.started) * 1000, 2),
            "stop": stop,
        }
