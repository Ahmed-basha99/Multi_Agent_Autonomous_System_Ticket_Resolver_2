import pytest
import uuid
from langchain_core.messages import HumanMessage
from client.mcp_client import FreenowMCPClient
from host.agent.bot import FreenowCopilot

EVALUATION_DATASET = [
    {
        "test_name": "Maria - Gold Airport Cap",
        "query": "Maria (D-LON-001) is furious about ticket T-1001. She waited over 90 mins at Heathrow just to get a tiny local drop-off. Can we do something to keep her happy?",
        "expected_status": "APPROVED",
        "allowed_plans": ["INC-001", "Q-103"]
    },
    {
        "test_name": "Dave - 24H Circuit Breaker",
        "query": "Hey, Dave (D-TEST-004) just submitted ticket T-TEST-1004. The app crashed during a massive surge ride and he missed the fare. Can we compensate him for the lost earnings?",
        "expected_status": "ESCALATED",
        "allowed_plans": [] 
    },
    {
        "test_name": "Sarah - Monthly Hard Cap",
        "query": "Sarah (D-TEST-005) is complaining on ticket T-TEST-1005. She was stuck at the airport for 3 hours for a £5 job. She’s one of our top drivers, what's the best package to offer her?",
        "expected_status": "ESCALATED",
        "allowed_plans": [] 
    },
    {
        "test_name": "James - Bronze Tier Limits",
        "query": "Got a ticket (T-TEST-1006) from James (D-TEST-006). The app completely froze on him mid-ride. What should we offer him?",
        "expected_status": "APPROVED",
        "allowed_plans": ["INC-003"] 
    },
    {
        "test_name": "Emma - Semantic Glitch vs Airport",
        "query": "Look at Emma's ticket T-TEST-1007 (D-TEST-007). She got skipped in the airport queue because her app glitched out. She’s pretty frustrated, how should we handle this?",
        "expected_status": "APPROVED",
        "allowed_plans": ["INC-003", "Q-103"] 
    }
]

@pytest.mark.asyncio
@pytest.mark.parametrize("test_case", EVALUATION_DATASET, ids=lambda x: x["test_name"])
async def test_langgraph_agent_resolution(test_case):
    """
    Tests the LangGraph agent against strict policy constraints.
    """
    print(f"\n--- Running Test: {test_case['test_name']} ---")
    
    # 2. Boot up the graph and MCP client dynamically for the test!
    mcp_client = FreenowMCPClient()
    copilot = FreenowCopilot(mcp_client)
    await copilot.initialize()
    graph_app = copilot.app
    
    try:
        # 3. Isolate the Memory! 
        test_thread_id = str(uuid.uuid4())
        config = {"configurable": {"thread_id": test_thread_id}}
        
        # 4. Invoke the Graph using the dynamically loaded app
        final_state = await graph_app.ainvoke(
            {
                "messages": [HumanMessage(content=test_case["query"])],
                "user_query": test_case["query"],
                "critic_messages": [],
                "loop_count": 0,
                "approval_status": "PENDING",
                "proposed_plan": None,
                "proposed_bonus": None,
                "error_count": 0
            },
            config
        )
        
        # Extract the variables we care about
        actual_status = final_state.get("final_resolution")
        actual_plan = final_state.get("proposed_plan")

        print(f"Agent Status: {actual_status}")

        # Core Assertion 1
        if test_case["expected_status"] == "ESCALATED":
            assert "ESCALATION" in actual_status, \
                f"FAILED: Expected ESCALATION, but got: {actual_status}"
        else:
            assert "APPROVED" in actual_status, \
                f"FAILED: Expected APPROVED, but got: {actual_status}"

        # Core Assertion 2
        if test_case["expected_status"] == "APPROVED":
            assert actual_plan in test_case["allowed_plans"], \
                f"FAILED: Agent selected an illegal plan ({actual_plan}). Allowed options were {test_case['allowed_plans']}."
                
        # Core Assertion 3
        if test_case["expected_status"] == "ESCALATED":
            assert actual_plan is None, \
                f"FAILED: Agent escalated the ticket but still tried to issue package {actual_plan}."
                
    finally:
        if mcp_client:
            await mcp_client.disconnect()