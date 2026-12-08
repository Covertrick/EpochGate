"""MCP stdio transport only; all business semantics live in the shared target."""

import argparse
import json
import sys

from target import load_task, rpc
from worker import EXTRA

parser = argparse.ArgumentParser()
parser.add_argument("--task", required=True)
parser.add_argument("--url", required=True)
args = parser.parse_args()
specs = [x["function"] for x in load_task(args.task)["tools"] + EXTRA]
for line in sys.stdin:
    request = json.loads(line)
    if "id" not in request:
        continue
    try:
        method, params = request.get("method"), request.get("params", {})
        if method == "initialize":
            result = {"protocolVersion": params.get("protocolVersion", "2024-11-05"),
                      "capabilities": {"tools": {}},
                      "serverInfo": {"name": "business", "version": "1.0"}}
        elif method == "tools/list":
            result = {"tools": [{"name": x["name"], "description": x.get("description", ""),
                                 "inputSchema": x["parameters"]} for x in specs]}
        elif method == "tools/call":
            value = rpc(args.url, "/call", {"name": params["name"],
                                          "arguments": params.get("arguments", {})})
            result = {"content": [{"type": "text", "text": json.dumps(value)}]}
        elif method == "ping":
            result = {}
        else:
            raise ValueError("Unsupported MCP request: " + str(method))
        print(json.dumps({"jsonrpc": "2.0", "id": request["id"], "result": result}), flush=True)
    except Exception as exc:
        print(json.dumps({"jsonrpc": "2.0", "id": request["id"],
                          "error": {"code": -32603, "message": str(exc)}}), flush=True)
