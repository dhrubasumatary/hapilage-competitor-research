"""Shared Apify caller: uses APIFY_API_TOKEN first, then APIFY_API_TOKEN_2 when the first is out of credit.
Keys come from .env and are never printed. Every switch is logged to data/logs/apify_key_switch.jsonl.
"""
import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path

from apify_client import ApifyClient
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
LIMIT = re.compile(r"402|usage limit|limit exceeded|not enough|insufficient|credit|payment|monthly usage|hard limit", re.I)


class OutOfCredit(Exception):
    pass


class Apify:
    def __init__(self):
        load_dotenv(ROOT / ".env")
        self.names = [n for n in ("APIFY_API_TOKEN_2", "APIFY_API_TOKEN_3", "APIFY_API_TOKEN_4") if os.environ.get(n)]  # key 1 (APIFY_API_TOKEN) is spent, owner ruling 2026-12-01
        if not self.names:
            raise SystemExit("APIFY_API_TOKEN_2/_3 missing in .env")
        self.i = 0
        self.client = ApifyClient(os.environ[self.names[0]])

    @property
    def key_name(self):
        return self.names[self.i]

    def _switch(self, why):
        if self.i + 1 >= len(self.names):
            raise OutOfCredit(f"all Apify keys spent ({why[:120]})")
        with (ROOT / "data" / "logs" / "apify_key_switch.jsonl").open("a", encoding="utf-8") as f:
            f.write(json.dumps({"at": datetime.now(timezone.utc).isoformat(), "from": self.names[self.i],
                                "to": self.names[self.i + 1], "why": why[:200]}) + "\n")
        self.i += 1
        self.client = ApifyClient(os.environ[self.names[self.i]])

    def call(self, actor, run_input, max_charge):
        """Run an actor and return (run, items). On a credit/limit error switch key and retry once per key."""
        while True:
            try:
                run = self.client.actor(actor).call(run_input=run_input, max_total_charge_usd=max_charge)
                msg = str(getattr(run, "status_message", "") or "")
                if LIMIT.search(msg) and not str(run.status).endswith("SUCCEEDED"):
                    raise RuntimeError(msg)
                items = list(self.client.dataset(run.default_dataset_id).iterate_items())
                return run, items
            except OutOfCredit:
                raise
            except Exception as e:
                if LIMIT.search(f"{type(e).__name__} {e}"):
                    self._switch(f"{type(e).__name__}: {e}")
                    continue
                raise

    def dataset_items(self, dataset_id):
        """Read a dataset that may belong to either account (tries each key, never prints it)."""
        for n in self.names:
            try:
                return list(ApifyClient(os.environ[n]).dataset(dataset_id).iterate_items())
            except Exception:
                continue
        raise RuntimeError(f"dataset {dataset_id} not readable with any configured key")
