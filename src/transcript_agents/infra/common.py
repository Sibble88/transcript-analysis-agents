"""
infra/common.py: shared setup for the whole project.

What it does:
  - loads the API key from env/.env, so the key never appears in the code
  - creates the Anthropic SDK client once
  - provides call_model(), the single function every model call goes through
  - provides small helpers for reading files

Why it exists: one place for setup means one place to change the model,
add logging, or add cost limits later.
"""

import csv
import json
import os
import re

import anthropic
from dotenv import load_dotenv

load_dotenv("env/.env")  # reads the key from env/.env
API_KEY = os.getenv("ANTHROPIC_API_KEY")
if not API_KEY:
    raise RuntimeError("ANTHROPIC_API_KEY is not set")  # fail fast with a clear message

client = anthropic.Anthropic(api_key=API_KEY, max_retries=4)  # the SDK retries transient errors with backoff
MODEL = "claude-haiku-5-5"  # cheap and fast for testing; check the docs' models page if this errors


def call_model(messages, system=None, tools=None, max_tokens=1000, temperature=None):
    """Send one request to the API and print token usage."""
    kwargs = {"model": MODEL, "max_tokens": max_tokens, "messages": messages}
    if system:
        kwargs["system"] = system
    if tools:
        kwargs["tools"] = tools
    if temperature is not None:
        kwargs["temperature"] = temperature
    message = client.messages.create(**kwargs)
    print(f"[usage] in={message.usage.input_tokens} out={message.usage.output_tokens} stop={message.stop_reason}")
    return message


def text_of(message):
    """Join all text blocks of a response into one string."""
    return "".join(b.text for b in message.content if b.type == "text")


def load_json(path):
    """Read a JSON file into Python objects."""
    with open(path) as f:
        return json.load(f)


def load_csv(path):
    """Read a CSV file into a list of dictionaries."""
    with open(path, newline="") as f:
        return list(csv.DictReader(f))

def extract_json(text: str):
    """Models sometimes wrap JSON in code fences; strip them, then parse."""
    text = re.sub(r"^```(?:json)?|```$", "", text.strip(), flags=re.MULTILINE).strip()
    return json.loads(text)