"""Check that two copies of Reeve behave as one installation.

Start the sample store with two copies behind the proxy, set it up, then run this:

    export REEVE_DOMAIN=localhost
    export COMPOSE_FILE=compose.yaml:compose.sample-store.yaml:compose.https.yaml:tests/compose.two-copies.yaml
    docker compose up -d --build
    uv run python -m tests.install_journey --sample-store
    uv run python -m tests.two_copies

On Windows, separate the files with semicolons instead of colons. This stops and
kills containers, so use an installation you can throw away.
"""

import asyncio
import json
import subprocess
import time

import httpx2
from mcp import Client
from mcp.client.streamable_http import streamable_http_client

from tests.deployed_config import console_url, credentials_path
from tests.install_journey import ROOT

BASE = console_url()
LEADER_MESSAGE = "now runs the background jobs"


def docker(*arguments, check=True):
    return subprocess.run(
        ["docker", *arguments], check=check, capture_output=True, text=True, timeout=90
    ).stdout


def copies(running_only=False):
    flags = [] if running_only else ["--all"]
    return docker("compose", "ps", *flags, "--quiet", "reeve").split()


def passed(message):
    print("PASS " + message, flush=True)


def inside(container, path, method="GET", body=None, headers=None, times=1):
    """Send requests to one particular copy, from inside its container. Returns statuses."""
    script = (
        "import json,sys,urllib.request as r,urllib.error as e\n"
        "p,m,b,h=json.loads(sys.argv[1])\n"
        "q=r.Request('http://127.0.0.1:8080'+p,method=m,data=json.dumps(b).encode() if b else None,"
        "headers={'Content-Type':'application/json','Host':'localhost:8080',**(h or {})})\n"
        "def send():\n"
        "  try: return r.urlopen(q,timeout=20).status\n"
        "  except e.HTTPError as error: return error.code\n"
        "print(json.dumps([send() for _ in range(int(sys.argv[2]))]))"
    )
    arguments = json.dumps([path, method, body, headers])
    return json.loads(docker("exec", container, "python", "-c", script, arguments, str(times)))


def announced(container, since):
    """Whether this copy took over the background jobs after the given time."""
    logs = subprocess.run(
        ["docker", "logs", "--since", str(since), container], capture_output=True, text=True
    )
    return LEADER_MESSAGE in logs.stderr


def leaders_since(moment):
    return [container for container in copies() if announced(container, f"{moment:.0f}")]


def current_leaders():
    """Ignore what a copy said before its last restart."""
    started = "{{.State.StartedAt}}"
    return [
        container
        for container in copies()
        if announced(container, docker("inspect", "--format", started, container).strip())
    ]


async def wait_for(condition, seconds, message):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if result := condition():
            return result
        await asyncio.sleep(1)
    raise AssertionError(message)


async def keep_calling(key, results, stop):
    """An AI client working steadily while copies come and go."""
    async with httpx2.AsyncClient(headers={"Authorization": f"Bearer {key}"}, timeout=40) as http:
        async with Client(streamable_http_client(f"{BASE}/mcp", http_client=http)) as client:
            tools = (await client.list_tools()).tools
            policy = next(tool.name for tool in tools if tool.name.startswith("policies__get"))
            while not stop.is_set():
                try:
                    result = await client.call_tool(policy, {"topic": "shipping"})
                    results.append("tool error" if result.is_error else "ok")
                except Exception as exc:
                    results.append(f"{type(exc).__name__}: {exc}")
                # Stay under the limit of 120 requests a minute.
                await asyncio.sleep(0.6)


async def main():
    containers = copies(running_only=True)
    assert len(containers) == 2, f"Expected two running copies, found {len(containers)}"
    sample = json.loads(credentials_path(ROOT).read_text("utf-8"))

    await wait_for(current_leaders, 60, "No copy ran the background jobs")
    elected = current_leaders()
    assert len(elected) == 1, "Both copies ran the background jobs"
    leader = elected[0]
    passed("one copy runs the background jobs")

    wrong = {"email": "nobody@example.com", "password": "not-the-password"}
    bursts = await asyncio.gather(
        *(
            asyncio.to_thread(inside, container, "/api/auth/login", "POST", wrong, times=8)
            for container in containers
        )
    )
    accepted = sum(bursts, []).count(401)
    # Ten are allowed at once, plus one if this takes six seconds, and fewer after a recent
    # run. Counting separately, the copies would accept all sixteen.
    assert accepted <= 11 and sum(bursts, []).count(429) == 16 - accepted, bursts
    passed("sign-in attempts count together, whichever copy answers")

    async with httpx2.AsyncClient(base_url=BASE, timeout=30) as http:
        login = await http.post(
            "/api/auth/login",
            json={"email": sample["admin_email"], "password": sample["admin_password"]},
        )
        login.raise_for_status()
        http.headers["X-CSRF-Token"] = login.json()["csrf_token"]
        issued = (await http.post("/api/keys", json={"name": "Two copies"})).json()
        call = {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}}
        bearer = {"Authorization": f"Bearer {issued['key']}", "Accept": "application/json"}
        assert all(inside(c, "/mcp", "POST", call, bearer)[0] != 401 for c in containers)
        await http.delete(f"/api/keys/{issued['record']['id']}")
        assert all(inside(c, "/mcp", "POST", call, bearer)[0] == 401 for c in containers)
        passed("revoking a key stops it on every copy at once")

        key = (await http.post("/api/keys", json={"name": "Steady client"})).json()["key"]
        results, stop = [], asyncio.Event()
        client = asyncio.create_task(keep_calling(key, results, stop))
        await wait_for(lambda: len(results) >= 5, 30, "The client could not make calls")

        moment = time.time()
        await asyncio.to_thread(docker, "stop", leader)
        successor = (await wait_for(lambda: leaders_since(moment), 30, "Nobody took over"))[0]
        assert successor != leader
        passed(f"another copy takes over in {time.time() - moment:.0f}s when the leader stops")

        await asyncio.to_thread(docker, "start", leader)
        await wait_for(
            lambda: "healthy" == docker(
                "inspect", "--format", "{{.State.Health.Status}}", leader
            ).strip(),
            60,
            "The copy did not come back",
        )
        moment = time.time()
        await asyncio.to_thread(docker, "kill", successor)
        recovered = (await wait_for(lambda: leaders_since(moment), 75, "Nobody took over"))[0]
        assert recovered == leader
        passed(f"another copy takes over in {time.time() - moment:.0f}s when the leader crashes")
        stop.set()
        await client
        await asyncio.to_thread(docker, "start", successor)
        failures = [result for result in results if result != "ok"]
        print(f"The client made {len(results)} calls; {len(failures)} failed: {failures[:3]}")
        assert len(failures) <= 1, "Only a call in progress during the crash may fail"
        passed("an AI client keeps working while copies stop, crash and return")


if __name__ == "__main__":
    asyncio.run(main())
