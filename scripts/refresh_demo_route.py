"""手动更新杭州模拟运单的固定路线。仅向高德 MCP 发送演示坐标，产物不含凭据。"""
import json
import os
from pathlib import Path
import sys
from urllib.parse import urlencode
import httpx

ROOT = Path(__file__).resolve().parents[1]
ORIGIN = "120.212,30.291"
DESTINATION = "120.164,30.250"


def route():
    key = next(line.split("=", 1)[1].strip().strip('"\'') for line in
               (ROOT / "agent/.env").read_text().splitlines() if line.startswith("MAP_API_KEY="))
    with httpx.Client(timeout=15, trust_env=False, headers={"Accept": "application/json, text/event-stream"}) as client:
        def request(method, seq=None, params=None):
            body = {"jsonrpc": "2.0", "method": method}
            if seq is not None:
                body.update(id=seq, params=params or {})
            response = client.post("https://mcp.amap.com/mcp", params={"key": key}, json=body)
            response.raise_for_status()
            if session := response.headers.get("mcp-session-id"):
                client.headers["Mcp-Session-Id"] = session
            if seq is not None:
                raw = next((line[5:] for line in response.text.splitlines() if line.startswith("data:")), response.text)
                return json.loads(raw)["result"]
        handshake = request("initialize", 1, {"protocolVersion": "2025-03-26", "capabilities": {},
                                              "clientInfo": {"name": "demo-route", "version": "1"}})
        client.headers["MCP-Protocol-Version"] = handshake["protocolVersion"]
        request("notifications/initialized")
        result = request("tools/call", 2, {"name": "maps_direction_driving",
                                          "arguments": {"origin": ORIGIN, "destination": DESTINATION}})
        path = json.loads(result["content"][0]["text"])["paths"][0]
        roads = list(dict.fromkeys(step["road"] for step in path["steps"] if step.get("road")))
        return {"distanceMeters": int(path["distance"]), "roads": roads, "mapUrl": "https://uri.amap.com/navigation?" +
                urlencode({"from": ORIGIN + ",城东演示仓", "to": DESTINATION + ",湖滨演示收货点", "mode": "car"})}


if __name__ == "__main__":
    try:
        data = route()
        target = ROOT / "web/src/customer/hangzhou-route.json"
        temp = target.with_suffix(".tmp")
        temp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n")
        os.replace(temp, target)
    except Exception as exc:
        sys.exit(f"更新未完成（{type(exc).__name__}），原路线保留。")
