import asyncio
import math
import os
from dataclasses import dataclass

LABEL = "SIMULATED_NON_SUBMISSION"
MODELS = {"openai": "gpt-5.4-mini", "ollama": "llama3.2",
          "gemini": "gemini-2.5-flash", "simulated": "offline-v1"}


@dataclass(frozen=True)
class Reply:
    text: str
    inputs: int
    outputs: int
    model: str
    response_id: str = ""


def number(key, default):
    value = float(os.getenv(key) or default)
    if not math.isfinite(value) or value < 0:
        raise ValueError(f"Invalid {key}")
    return value


class Provider:
    def __init__(self, name=None, *, submission=False, delay=None):
        self.name = name or os.getenv("LLM_PROVIDER", "simulated").lower()
        if self.name not in MODELS:
            raise ValueError("Unsupported LLM_PROVIDER")
        self.simulated = self.name == "simulated"
        self.model = os.getenv(self.name.upper() + "_MODEL") or MODELS[self.name]
        self.delay = number("SIMULATED_DELAY_SECONDS", 0.6) if delay is None else delay
        self.rates = None
        if self.simulated:
            self.rates = (1, 4)  # Illustrative units only
        elif os.getenv("INPUT_USD_PER_MILLION") and os.getenv("OUTPUT_USD_PER_MILLION"):
            self.rates = (number("INPUT_USD_PER_MILLION", 0),
                          number("OUTPUT_USD_PER_MILLION", 0))
        if submission or os.getenv("SUBMISSION_MODE", "").lower() in ("1", "true", "yes"):
            if self.simulated or not os.getenv("SENTRY_DSN") or self.rates is None:
                raise ValueError("Submission requires a real model, SENTRY_DSN and both rates")
        if self.name in ("gemini", "openai") and not os.getenv(self.name.upper() + "_API_KEY"):
            raise ValueError(f"Missing {self.name.upper()}_API_KEY")

    async def chat(self, stage, prompt):
        if self.simulated:
            await asyncio.sleep(self.delay)
            text = {"plan": "Check blockers and CI, then verify rollback.",
                    "review": "Investigate tenant routing and failed migration.",
                    "report": "NO-GO. Resolve both blockers and rerun migration CI."}[stage]
            return Reply(text, (len(prompt.encode()) + 3) // 4, (len(text) + 3) // 4, self.model)
        async with asyncio.timeout(90):
            if self.name == "gemini":
                from google import genai
                from google.genai import types

                options = types.HttpOptions(retry_options=types.HttpRetryOptions(attempts=1))
                async with genai.Client(api_key=os.environ["GEMINI_API_KEY"],
                                        http_options=options).aio as client:
                    result = await client.models.generate_content(model=self.model, contents=prompt)
                    usage = result.usage_metadata
                    inputs = usage.prompt_token_count
                    return Reply(result.text or "", inputs, usage.total_token_count - inputs,
                                 result.model_version or self.model, result.response_id or "")
            from openai import AsyncOpenAI

            options = {}
            if self.name == "ollama":
                options = {"base_url": os.getenv("OLLAMA_BASE_URL") or "http://localhost:11434/v1",
                           "api_key": "ollama"}
            async with AsyncOpenAI(max_retries=0, **options) as client:
                result = await client.chat.completions.create(
                    model=self.model, messages=[{"role": "user", "content": prompt}])
                return Reply(result.choices[0].message.content or "", result.usage.prompt_tokens,
                             result.usage.completion_tokens, result.model, result.id)
