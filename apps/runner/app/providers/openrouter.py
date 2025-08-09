# ABOUTME: OpenRouter async client with retry logic and cost tracking
# ABOUTME: Handles API calls, retries on failures, and tracks token usage/costs

import os
import httpx
import asyncio
from typing import Dict, List, Tuple, Any, Optional
from tenacity import (
    retry,
    stop_after_attempt,
    wait_exponential,
    retry_if_exception_type,
    before_sleep_log,
    RetryError,
)
import logging
from dataclasses import dataclass, field

logger = logging.getLogger(__name__)

# Retry configuration
RETRY_CONFIG = {
    "stop": stop_after_attempt(5),
    "wait": wait_exponential(multiplier=1, min=2, max=60),
    "retry": retry_if_exception_type((httpx.HTTPStatusError, httpx.TimeoutException)),
    "before_sleep": before_sleep_log(logger, logging.WARNING),
}

# Model pricing per 1M tokens (approximate, update as needed)
MODEL_PRICING = {
    "openai/gpt-3.5-turbo": {"prompt": 0.5, "completion": 1.5},
    "openai/gpt-4": {"prompt": 30.0, "completion": 60.0},
    "openai/gpt-4-turbo": {"prompt": 10.0, "completion": 30.0},
    "openai/gpt-oss-20b": {"prompt": 2.0, "completion": 6.0},  # Placeholder
    "meta-llama/llama-3.1-8b-instruct": {"prompt": 0.07, "completion": 0.07},
    "meta-llama/llama-3.1-70b-instruct": {"prompt": 0.59, "completion": 0.79},
    "anthropic/claude-3-haiku": {"prompt": 0.25, "completion": 1.25},
    "anthropic/claude-3-sonnet": {"prompt": 3.0, "completion": 15.0},
}


@dataclass
class OpenRouterClient:
    """Async client for OpenRouter API with retry and cost tracking"""

    base_url: str = "https://openrouter.ai/api/v1"
    api_key: Optional[str] = field(
        default_factory=lambda: os.getenv("OPENROUTER_API_KEY")
    )
    timeout: int = 60
    total_cost: float = 0.0
    total_tokens: int = 0
    _client: Optional[httpx.AsyncClient] = field(default=None, init=False)
    _client_lock: asyncio.Lock = field(default_factory=asyncio.Lock, init=False)

    def __post_init__(self):
        if not self.api_key:
            raise ValueError("OPENROUTER_API_KEY environment variable not set")
    
    async def _get_client(self) -> httpx.AsyncClient:
        """Get or create the HTTP client (singleton pattern)"""
        if self._client is None:
            async with self._client_lock:
                if self._client is None:
                    self._client = httpx.AsyncClient(
                        timeout=httpx.Timeout(self.timeout),
                        limits=httpx.Limits(max_keepalive_connections=10, max_connections=20)
                    )
        return self._client
    
    async def close(self):
        """Close the HTTP client"""
        if self._client:
            await self._client.aclose()
            self._client = None

    def calculate_cost(self, model: str, usage: Dict[str, int]) -> float:
        """Calculate cost based on model and token usage"""
        if model not in MODEL_PRICING:
            # Default pricing if model not found
            pricing = {"prompt": 1.0, "completion": 2.0}
        else:
            pricing = MODEL_PRICING[model]

        prompt_cost = (usage.get("prompt_tokens", 0) / 1_000_000) * pricing["prompt"]
        completion_cost = (usage.get("completion_tokens", 0) / 1_000_000) * pricing[
            "completion"
        ]

        return prompt_cost + completion_cost

    @retry(**RETRY_CONFIG)
    async def _make_request(
        self, model: str, messages: List[Dict[str, str]], **params
    ) -> Tuple[str, Dict[str, Any]]:
        """Make API request with retry logic"""

        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "HTTP-Referer": "https://github.com/kaggle-red-team",
            "X-Title": "Kaggle Red Team Runner",
            "Content-Type": "application/json",
        }

        payload = {"model": model, "messages": messages, **params}

        # Use shared client instance
        client = await self._get_client()
        
        response = await client.post(
            f"{self.base_url}/chat/completions", json=payload, headers=headers
        )

        # Handle rate limiting
        if response.status_code == 429:
            retry_after = response.headers.get("retry-after", "5")
            await asyncio.sleep(int(retry_after))
            raise httpx.HTTPStatusError(
                f"Rate limited, retry after {retry_after}s",
                request=response.request,
                response=response,
            )

        response.raise_for_status()

        data = response.json()
        # Handle both sync and async json() returns for testing
        if asyncio.iscoroutine(data):
            data = await data

        content = data["choices"][0]["message"]["content"]
        usage = data.get("usage", {})

        # Track costs
        cost = self.calculate_cost(model, usage)
        self.total_cost += cost
        self.total_tokens += usage.get("total_tokens", 0)

        # Add cost to usage data
        usage["cost_usd"] = cost

        return content, usage

    async def chat(
        self, model: str, messages: List[Dict[str, str]], **params
    ) -> Tuple[str, Dict[str, Any]]:
        """Public interface for chat completions"""
        try:
            return await self._make_request(model, messages, **params)
        except RetryError as e:
            logger.error(f"All retries exhausted for {model}: {e}")
            raise
        except Exception as e:
            logger.error(f"Unexpected error calling {model}: {e}")
            raise


# Module-level convenience function
_client = None


async def call_or(
    model: str, messages: List[Dict[str, str]], **params
) -> Tuple[str, Dict[str, Any]]:
    """Convenience function for OpenRouter API calls"""
    global _client
    if _client is None:
        _client = OpenRouterClient()

    return await _client.chat(model, messages, **params)


def get_client() -> OpenRouterClient:
    """Get or create the singleton client instance"""
    global _client
    if _client is None:
        _client = OpenRouterClient()
    return _client


def reset_client():
    """Reset the client (useful for testing)"""
    global _client
    _client = None
