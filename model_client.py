"""Small HTTP connection to an existing AI model; Python standard library only.

No default provider/model is selected. API adapters need a real access check
before using their outputs in an experiment. Secrets are never put into logs.
"""

import json
import time
import urllib.error
import urllib.parse
import urllib.request


class ModelClient:
    def __init__(self, provider: str, model: str, api_key: str,
                 max_output_tokens: int = 4096, timeout: int = 90):
        if provider not in {"openai", "gemini"}:
            raise ValueError("Choose openai or gemini. A university service needs its own adapter.")
        if not model.strip() or not api_key.strip():
            raise ValueError("A model name and API key are required for a live call.")
        if max_output_tokens < 16:
            raise ValueError("max_output_tokens must be at least 16.")
        self.provider, self.model = provider, model.strip()
        self._api_key = api_key.strip()
        self.max_output_tokens, self.timeout = max_output_tokens, timeout
        self.calls = []

    def complete_json(self, role: str, instructions: str,
                      payload: dict, schema: dict) -> dict:
        record = {"role": role, "provider": self.provider, "requested_model": self.model,
                  "instructions": instructions, "input": payload, "status": "started"}
        self.calls.append(record)
        started = time.perf_counter()
        try:
            url, headers, body = self._request(instructions, payload, schema, role)
            request = urllib.request.Request(url, data=json.dumps(body).encode(),
                                             headers=headers, method="POST")
            try:
                with urllib.request.urlopen(request, timeout=self.timeout) as response:
                    native = json.load(response)
            except urllib.error.HTTPError as error:
                hints = {401: "Check API access/key", 403: "Check model permission",
                         429: "Check quota/rate limits", 400: "Check model and request support"}
                raise RuntimeError(f"AI service HTTP {error.code}: "
                                   f"{hints.get(error.code, 'check the service')}. "
                                   "No automatic retry was made.") from None
            except (urllib.error.URLError, TimeoutError):
                raise RuntimeError("AI connection failed or timed out. No automatic retry was made.") from None
            # Keep billed usage even if the provider reports an incomplete answer.
            record["usage"] = native.get("usage" if self.provider == "openai" else "usageMetadata", {})
            record["resolved_model"] = native.get("model", self.model) if self.provider == "openai" else native.get("modelVersion", self.model)
            record["response_id"] = native.get("id") if self.provider == "openai" else native.get("responseId")
            text, usage, resolved_model, response_id = self._extract(native)
            record.update({"raw_text": text, "usage": usage, "resolved_model": resolved_model,
                           "response_id": response_id})
            value = json.loads(text)
            if not isinstance(value, dict):
                raise ValueError("The AI response was not a JSON object.")
            record.update({"output": value, "status": "completed"})
            return value
        except Exception as error:
            record.update({"status": "error", "error_type": type(error).__name__})
            raise
        finally:
            record["seconds"] = round(time.perf_counter() - started, 4)

    def _request(self, instructions, payload, schema, role):
        data = json.dumps(payload, ensure_ascii=False)
        headers = {"Content-Type": "application/json"}
        if self.provider == "openai":
            headers["Authorization"] = "Bearer " + self._api_key
            body = {"model": self.model, "instructions": instructions, "input": data,
                    "max_output_tokens": self.max_output_tokens, "store": False,
                    "text": {"format": {"type": "json_schema", "name": role + "_response",
                                        "strict": True, "schema": schema}}}
            return "https://api.openai.com/v1/responses", headers, body
        headers["x-goog-api-key"] = self._api_key
        name = urllib.parse.quote(self.model.removeprefix("models/"), safe="")
        body = {"systemInstruction": {"parts": [{"text": instructions}]},
                "contents": [{"role": "user", "parts": [{"text": data}]}],
                "generationConfig": {"candidateCount": 1,
                    "maxOutputTokens": self.max_output_tokens,
                    "responseFormat": {"text": {"mimeType": "APPLICATION_JSON", "schema": schema}}}}
        return f"https://generativelanguage.googleapis.com/v1beta/models/{name}:generateContent", headers, body

    def _extract(self, native):
        if self.provider == "openai":
            if native.get("status") != "completed":
                raise RuntimeError("The AI response was incomplete. Inspect token limits/model support.")
            blocks = [part for item in native.get("output", [])
                      for part in item.get("content", [])]
            if any(p.get("type") == "refusal" for p in blocks):
                raise RuntimeError("The AI declined the request.")
            text = "".join(p.get("text", "") for p in blocks if p.get("type") == "output_text")
            usage = native.get("usage", {})
            return text, usage, native.get("model", self.model), native.get("id")
        candidates = native.get("candidates", [])
        if len(candidates) != 1 or candidates[0].get("finishReason") != "STOP":
            raise RuntimeError("The AI response was blocked or incomplete; no usable answer was returned.")
        text = "".join(p.get("text", "") for p in candidates[0].get("content", {}).get("parts", [])
                       if not p.get("thought", False))
        return text, native.get("usageMetadata", {}), native.get("modelVersion", self.model), native.get("responseId")
