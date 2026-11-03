"""Exercise the real MetaLLM client against a local OpenAI-compatible fake server.

Proves the request shapes (tool calls, tool results, image input) serialize, usage is
priced into the ledger, and the BadRequest fallbacks work, without spending credits.
"""

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

from flatline.verifier import Spec

REF = Path(__file__).with_name("reference_controller.py").read_text().replace(
    '"cap_kwh": 8.0, "cap_kw": 8000.0', '"cap_kwh": 15.0, "cap_kw": 9000.0')


class Fake(BaseHTTPRequestHandler):
    seen: list = []

    def log_message(self, *a):
        pass

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        Fake.seen.append(body)
        tc = body.get("tool_choice")
        if isinstance(tc, dict):  # pretend the server only accepts "required"
            return self._send(400, {"error": {"message": "tool_choice object not supported", "type": "invalid_request_error"}})
        tools = [t["function"]["name"] for t in body.get("tools", [])]
        if "set_constraints" in tools:
            args = dict(Spec().to_dict(), source_excerpt="fake")
            msg = {"role": "assistant", "content": None, "tool_calls": [
                {"id": "c1", "type": "function", "function": {"name": "set_constraints", "arguments": json.dumps(args)}}]}
        elif "propose_controller" in tools:
            msg = {"role": "assistant", "content": None, "tool_calls": [
                {"id": f"c{len(Fake.seen)}", "type": "function",
                 "function": {"name": "propose_controller", "arguments": json.dumps({"rationale": "fake", "code": REF})}}]}
        else:
            assert any(isinstance(m.get("content"), list) and m["content"][1]["type"] == "image_url"
                       for m in body["messages"]), "critic must receive an image"
            msg = {"role": "assistant", "content": "fake critique"}
        self._send(200, {"id": "x", "object": "chat.completion", "created": 0, "model": body["model"],
                         "choices": [{"index": 0, "message": msg, "finish_reason": "stop"}],
                         "usage": {"prompt_tokens": 1000, "completion_tokens": 100, "total_tokens": 1100}})

    def _send(self, code, obj):
        data = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


@pytest.fixture()
def server():
    srv = HTTPServer(("127.0.0.1", 0), Fake)
    th = threading.Thread(target=srv.serve_forever, daemon=True)
    th.start()
    yield f"http://127.0.0.1:{srv.server_port}/v1"
    srv.shutdown()


def test_live_client_against_fake_server(server, tmp_path, monkeypatch):
    from flatline import llm as L
    from flatline.agent import Agent, AgentConfig
    monkeypatch.setattr(L, "LEDGER", tmp_path / "ledger.jsonl")
    Fake.seen = []
    client = L.MetaLLM(base_url=server, api_key="test-only", run_cap_usd=5.0, budget_usd=140.0)
    cfg = AgentConfig(max_iters=3, patience=1, quick_baselines=True, out_dir=str(tmp_path / "runs"))
    res = Agent(client, cfg, log=lambda *_: None).run()
    run = json.loads((Path(res["out"]) / "run.json").read_text())
    assert run["live"] is True and run["best_iter"] == 1
    assert run["stop_reason"] == "converged"
    # second designer turn must carry the tool result for the first proposal
    design_calls = [b for b in Fake.seen if any(t["function"]["name"] == "propose_controller" for t in b.get("tools", []))
                    and b.get("tool_choice") == "required"]
    assert any(m["role"] == "tool" for m in design_calls[-1]["messages"])
    assert L.spent_usd() == pytest.approx(run["usage"]["usd"], abs=1e-4)
    assert run["usage_by_model"]["muse-wonder-1.0"]["calls"] >= 2
