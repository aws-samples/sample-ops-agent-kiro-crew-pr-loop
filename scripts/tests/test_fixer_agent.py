"""The fixer agent config matches what crew/run-agent.sh trusts.
With --agent in headless mode, kiro-cli 3.11 denies any tool missing from the
agent's allowedTools, even when --trust-tools names it.
"""
import json
import os
import re
ROOT = os.path.join(os.path.dirname(__file__), "..", "..")
AGENT = json.load(open(os.path.join(ROOT, "crew", "agents", "closed-loop-fixer.json"), encoding="utf-8"))
RUN_AGENT = open(os.path.join(ROOT, "crew", "run-agent.sh"), encoding="utf-8").read()
def default_trust_tools():
    match = re.search(r'TRUST_TOOLS="\$\{KIRO_TRUST_TOOLS:-([^}]*)\}"', RUN_AGENT)
    assert match, "default TRUST_TOOLS not found in run-agent.sh"
    return match.group(1).split(",")
def test_every_trusted_tool_is_allowed_by_the_agent():
    missing = [tool for tool in default_trust_tools() if tool not in AGENT["allowedTools"]]
    assert missing == []
def test_allowed_tools_are_declared_tools():
    assert set(AGENT["allowedTools"]) <= set(AGENT["tools"])
def test_shell_deny_list_keeps_the_guardrails():
    denied = AGENT["toolsSettings"]["execute_bash"]["deniedCommands"]
    for pattern in ("gh .*", "git push.*", "git commit.*", "git remote.*", "git config.*", "curl .*", "wget .*"):
        assert pattern in denied
