from hackbot_agents.bug_fix.agent import remind_to_report


async def test_reminds_to_report_only_once():
    first = await remind_to_report({"stop_hook_active": False}, None, None)
    assert first["decision"] == "block"
    assert "feedback_report_problem" in first["reason"]

    assert await remind_to_report({"stop_hook_active": True}, None, None) == {}
