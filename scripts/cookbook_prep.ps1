# Generates the LangChain + CrewAI PR assets from this repo's examples.
# Run from the AgentGuard repo root.

param(
  [string]$LangchainForkPath = "..\langchain",
  [string]$CrewAIForkPath    = "..\crewAI"
)

$ErrorActionPreference = "Stop"

# --- LangChain cookbook notebook -------------------------------------------
$lcNotebook = @'
{
 "cells": [
  {"cell_type": "markdown", "metadata": {}, "source": [
    "# Idempotent LangChain tools with AgentGuard\n",
    "\n",
    "Agents retry. Agents hand off. Agents crash. Each of those can double-charge a card or double-book a seat. Hashing the request bytes misses it because the LLM reworders its JSON on every attempt. AgentGuard fingerprints the *intent* instead.\n"
  ]},
  {"cell_type": "code", "execution_count": null, "metadata": {}, "outputs": [], "source": [
    "!pip install -q agentguard langchain-core"
  ]},
  {"cell_type": "code", "execution_count": null, "metadata": {}, "outputs": [], "source": [
    "from langchain_core.tools import tool\n",
    "from agentguard import Guard\n",
    "from agentguard.adapters.langchain import guarded_tool\n",
    "\n",
    "class _Airline:\n",
    "    def __init__(self): self.bookings = []\n",
    "    def book(self, p, o, d, dt):\n",
    "        self.bookings.append((p, o, d, dt))\n",
    "        return {'id': f'BK-{len(self.bookings):04d}'}\n",
    "airline = _Airline()\n",
    "guard = Guard()\n",
    "\n",
    "@guarded_tool(guard=guard, action_type='book_flight', resource='airline.book',\n",
    "              extract_params=lambda p,o,d,dt: {'passenger':p,'from':o,'to':d,'date':dt})\n",
    "@tool\n",
    "def book_flight(passenger: str, origin: str, destination: str, date: str) -> dict:\n",
    "    return airline.book(passenger, origin, destination, date)\n",
    "\n",
    "book_flight.invoke({'passenger':'Ada','origin':'LHR','destination':'JFK','date':'2027-01-15'})\n",
    "book_flight.invoke({'passenger':'ADA','origin':'LHR','destination':'JFK','date':'2027-01-15'})\n",
    "print(f'Bookings executed: {len(airline.bookings)}')  # 1"
  ]}
 ],
 "metadata": {"kernelspec": {"display_name": "Python 3", "name": "python3"}},
 "nbformat": 4, "nbformat_minor": 4
}
'@

if (Test-Path $LangchainForkPath) {
  $target = Join-Path $LangchainForkPath "cookbook\agentguard_idempotent_tools.ipynb"
  New-Item -ItemType Directory -Force -Path (Split-Path $target) | Out-Null
  Set-Content -Path $target -Value $lcNotebook -Encoding UTF8
  Write-Host "LangChain notebook written to $target"
} else {
  Write-Warning "LangChain fork not at $LangchainForkPath — skipping. Fork + clone first."
}

# --- CrewAI docs + example -------------------------------------------------
$crewDoc = @'
---
title: Idempotent tools with AgentGuard
description: Make side-effecting tools execute exactly once across retries, crashes, and agent handoffs.
---

A production agent crew is especially prone to double-executing side effects:
Agent A runs a booking tool, hands off to Agent B before the ack returns,
Agent B retries the same tool. Two bookings, two charges.

AgentGuard is a small idempotency SDK. One decorator wraps your tool; a
retried or handed-off call returns the first result instead of executing again.

```python
from crewai.tools import tool
from agentguard import Guard
from agentguard.adapters.crewai import guarded_crewai_tool

guard = Guard()

@guarded_crewai_tool(
    guard=guard,
    action_type="charge_card",
    resource="stripe.charge",
    extract_params=lambda recipient, amount_usd: {
        "recipient": recipient, "amount": amount_usd, "currency": "USD",
    },
)
@tool("charge_card")
def charge_card(recipient: str, amount_usd: float) -> dict:
    return stripe.Charge.create(
        amount=int(amount_usd * 100), currency="usd", customer=recipient,
    )
```

A crew where Agent A calls `charge_card` and Agent B retries the same intent
executes exactly one charge instead of two.

See the [AgentGuard repo](https://github.com/abhaysachan007/agentguard) for
backends (SQLite, Postgres, Redis), adapters, and a fault-injection harness.
'@

if (Test-Path $CrewAIForkPath) {
  $target = Join-Path $CrewAIForkPath "docs\en\concepts\idempotent-tools.mdx"
  New-Item -ItemType Directory -Force -Path (Split-Path $target) | Out-Null
  Set-Content -Path $target -Value $crewDoc -Encoding UTF8
  Write-Host "CrewAI doc written to $target"
} else {
  Write-Warning "CrewAI fork not at $CrewAIForkPath — skipping. Fork + clone first."
}

Write-Host ""
Write-Host "Done. Now cd into each fork, commit, and gh pr create (see PUSH.md)."
