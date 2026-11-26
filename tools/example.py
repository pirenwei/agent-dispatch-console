#!/usr/bin/env python3
"""Self-contained Python adapter and synthetic receipt example for Dispatch Console."""
import argparse
import ipaddress
import json
import os
import sys
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener


class NoRedirect(HTTPRedirectHandler):
    """A credential must never travel to another endpoint after a redirect."""
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def trusted_transport(url):
    parts = urlsplit(url)
    if not parts.hostname or parts.username or parts.password or parts.query or parts.fragment:
        return False
    if parts.scheme == "https":
        return True
    if parts.scheme == "http":
        if parts.hostname == "localhost":
            return True
        try:
            return ipaddress.ip_address(parts.hostname).is_loopback
        except ValueError:
            pass
    return False


class DispatchClient:
    def __init__(self, base_url, project_token):
        if not trusted_transport(base_url):
            raise ValueError("DISPATCH_BASE_URL must use HTTPS or loopback HTTP")
        if not project_token:
            raise ValueError("Set DISPATCH_PROJECT_TOKEN or DISPATCH_TOKEN_FILE")
        self.site = base_url.rstrip("/")
        self.token = project_token
        self.opener = build_opener(NoRedirect())

    def request(self, method, path, body=None, retries=0):
        headers = {"Authorization": "Bearer " + self.token, "Accept": "application/json"}
        payload = None
        if body is not None:
            headers["Content-Type"] = "application/json"
            payload = json.dumps(body, ensure_ascii=False).encode()
        request = Request(self.site + "/api/v1/" + path, payload, headers, method=method)
        for attempt in range(retries + 1):
            try:
                with self.opener.open(request, timeout=10) as response:
                    return json.load(response)
            except HTTPError as err:
                if err.code not in (502, 503, 504) or attempt == retries:
                    raise RuntimeError("Dispatch API returned HTTP %d" % err.code) from None
            except (URLError, TimeoutError, ConnectionError):
                if attempt == retries:
                    raise RuntimeError("Could not reach the dispatch endpoint") from None
            time.sleep(0.3 * 2 ** attempt)

    def create(self, external_id, title, public_title=None):
        body = {"externalId": external_id, "title": title}
        if public_title:
            body["publicTitle"] = public_title
        return self.request("POST", "runs", body, retries=2)

    def event(self, run_id, receipt):
        return self.request("POST", "runs/" + run_id + "/events", receipt, retries=2)

    def snapshot(self, run_id, after=0):
        return self.request("GET", "runs/%s?after=%d" % (run_id, after), retries=2)

    def ticket(self, run_id):
        return self.request("POST", "runs/" + run_id + "/tickets", {})


def example(client, public, show_link):
    run = client.create("example-" + uuid.uuid4().hex, "开发接入示例 · 合成任务", "接入示例 · 合成任务回执")
    rid = run["id"]
    steps = [
        ("run", None, 1, "workflow", "running", "合成任务开始"),
        ("sample", "run", 1, "tool", "running", "示例工具开始记录"),
        ("sample", "run", 2, "tool", "succeeded", "示例工具写入完成"),
        ("run", None, 2, "workflow", "succeeded", "合成任务完成"),
    ]
    for step, parent, seq, actor, state, label in steps:
        receipt = {"eventId": "%s-%d" % (step, seq), "stepId": step, "parentStepId": parent,
                   "sourceSequence": seq, "occurredAt": datetime.now(timezone.utc).isoformat(),
                   "state": state, "actorKind": actor, "label": label, "publicLabel": label}
        client.event(rid, receipt)
    snapshot = client.snapshot(rid)
    if len(snapshot["events"]) != len(steps) or snapshot["run"]["status"] != "succeeded":
        raise RuntimeError("Snapshot did not match the submitted receipts")
    result = {"id": rid, "status": snapshot["run"]["status"], "eventCount": snapshot["run"]["eventCount"]}
    if public:
        client.request("PATCH", "runs/" + rid + "/visibility", {"public": True})
        result["view"] = client.site + "/#run/" + rid
    elif show_link:
        ticket = client.ticket(rid)
        result["view"] = client.site + "/#run/" + rid + "?ticket=" + ticket["token"]
        result["linkExpiresAt"] = ticket["expiresAt"]
    print(json.dumps(result, ensure_ascii=False, indent=2))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    access = parser.add_mutually_exclusive_group()
    access.add_argument("--public", action="store_true", help="Publish this synthetic example using a long-lived project")
    access.add_argument("--viewer-link", action="store_true", help="Print a sensitive, short-lived read-only URL")
    args = parser.parse_args()
    try:
        token_file = os.environ.get("DISPATCH_TOKEN_FILE")
        token = (os.environ.get("DISPATCH_PROJECT_TOKEN") or
                 (Path(token_file).read_text(encoding="utf-8").strip() if token_file else ""))
        client = DispatchClient(os.environ.get("DISPATCH_BASE_URL", "http://127.0.0.1:18876"), token)
        example(client, args.public, args.viewer_link)
    except (OSError, ValueError, RuntimeError) as err:
        parser.exit(1, str(err) + "\n")


if __name__ == "__main__":
    main()
