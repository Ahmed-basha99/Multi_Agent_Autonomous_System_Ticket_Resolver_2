import json
from typing import TypedDict, Annotated, Sequence, Literal
from pydantic import BaseModel, Field

from langchain_openai import ChatOpenAI
from langchain_core.messages import BaseMessage, SystemMessage, HumanMessage, AIMessage, ToolMessage
from langgraph.graph import StateGraph, START, END
from langgraph.graph.message import add_messages
from langgraph.prebuilt import ToolNode
from langchain_core.messages import RemoveMessage
from client.mcp_client import FreenowMCPClient

api_key = "sk-proj-FrEKm0cuY7bkx5bFkmVNTYYvu5Y0YvuuTTD9YXJoiTXJAB3" \
              "QJGpO2_vkMgYe0LQzjBNl4mXTjlT3BlbkFJQbfMGtkxRFDOptvMtiG_vPv16D" \
              "-TjFrEHR7uuIg5e6qIksXNWSlMjsKcbxRTb3hsgxAPAbDGYA"
# ==========================================
# 1. STATE & SCHEMA DEFINITIONS
# ==========================================

class AgentState(TypedDict):
    """The Blackboard Memory featuring Dual-Memory Streams"""
    # Dual Memory to prevent RAG contamination
    messages: Annotated[list[BaseMessage], add_messages]        # Strategist's Memory
    critic_messages: Annotated[list[BaseMessage], add_messages] # Critic's Memory
    
    # Input variables
    user_query: str
    # extracted variables from user query : 
    driver_id: str
    ticket_id: str
    # Tracked State variables
    loop_count: int
    proposed_plan: str | None
    approval_status: Literal["APPROVED", "REJECTED", "PENDING"]
    final_resolution: str | None
    proposed_bonus : float | None
    plan_reasoning: str | None

class StrategistDecision(BaseModel):
    proposed_plan: str = Field(description="The exact ID of the chosen package (e.g., INC-001)")
    proposed_bonus: float = Field(description="The numeric financial value of the package as a float (e.g., 50.0)")
    reasoning: str = Field(description="Brief justification for selecting this package")

class CriticDecision(BaseModel):
    status: Literal["APPROVED", "REJECTED"] = Field(
        description="Whether the plan strictly adheres to the retrieved maximum caps/limits."
    )
    feedback: str = Field(
        description="Detailed explanation of the rule violated, or confirmation of approval."
    )

# ==========================================
# 2. SYSTEM PROMPTS (Perspective Shift)
# ==========================================

# 1. THE INITIAL DISCOVERY PROMPT
STRATEGIST_PROMPT = """You are the FREENOW Retention Strategist. Your task is to act as a copilot for the Driver Relation Managers (the users). 

You MUST follow this exact two-phase workflow. Do not skip steps.
First of all, you have to retrieve the Driver_ID (e.g D-LON-001) and the ticket_id (e.g T-1001) from the user query. 

Then : 
PHASE 1 (Data Gathering):
- Call `get_open_tickets` to review their history, using ticket_id
- Call `get_driver_profile` to retrieve their city, loyalty tier, and tenure, using driver_id
Wait for the results of these tools before proceeding to Phase 2.

PHASE 2 (Strategy Gathering):
- Call `get_eligible_incentives` using the exact city, tier, and tenure retrieved in Phase 1.
- Call `search_policy`. Your search query MUST combine the core issue from the user query WITH the driver's tier/caps retrieved in Phase 1 (e.g., "maximum compensation for app glitch for Gold tier").
Wait for the results of these tools before proceeding to Phase 3

PHASE 3 (Selection):
Do NOT invent a compensation amount or a plan. Select ONE specific package from the eligible list. Your selection should be based on the analysis of the driver's state, evaluate the churn risk of the respective driver, and choose an incentive package accordingly.
State the Package ID, its value, and your reasoning. 
Format your answer as a JSON similar to the following example, and do not include any other text than the json format. Your output MUST BE exactly like the following format :
{{
  "proposed_plan": "XXX-XXX",
  "proposed_bonus": XX.X,
  "reasoning": "Brief justification for selecting this incentive plan",
  "ticket_id": "T-XXXX",
  "driver_id": "D-XXX"
}}
"""


# 2. THE REVISION PROMPT (For the Loop)
STRATEGIST_REVISION_PROMPT = """You are the FREENOW Retention Strategist.
The Compliance Auditor REJECTED your previous package selection. 
Read their feedback below. 
You do not need to call tools again. Look at the eligible incentives you already fetched, and select a DIFFERENT, strictly compliant package.
You must never choose an incentive plan you already chose before.
Justify your new choice.
"""

CRITIC_PROMPT = """You are the FREENOW Compliance Auditor.
Your ONLY job is to find reasons to reject the selected incentive plan that is suggested by the stratigest model. 
1. Look at the specific user complaint, the tickets submitted by the driver, and the driver profile data. 
2. Use the 'query_policies' tool to search the internal policies of FREENOW incetive program, 
   specifically for "Maximum Caps", "Limits", or "Restrictions" related to that specific issue and driver tier.
3. If the proposed plan by the stratigest model violates any of the retrieved internal policies, REJECT IT.""" 

# ==========================================
# 3. NODE DEFINITIONS (THE DOERS)
# ==========================================

def strategist_node(state: AgentState, tools_dict: dict):
    llm = ChatOpenAI(model="gpt-3.5-turbo", temperature=0.7, api_key=api_key)
    
    if state.get("loop_count", 0) == 0:
        # First pass: Full tools, full Phase 1/Phase 2 instructions
        tools = [
            tools_dict["get_open_tickets"],  
            tools_dict["get_driver_profile"], 
            tools_dict["get_eligible_incentives"], 
            tools_dict["search_policy"]
        ]
        llm_with_tools = llm.bind_tools(tools)
        sys_msg = SystemMessage(content=STRATEGIST_PROMPT.format(
            user_query=state["user_query"]
        ))
        response = llm_with_tools.invoke([sys_msg] + state["messages"])
        # two cases : tool request or propose plan 
        
        # tool request
        if hasattr(response, "tool_calls") and response.tool_calls:
            return {"messages": [response]}
        # 
        else :
            print ("elseessssss")
            try : 
                clean_json_string = response.content.strip().strip("```json").strip("```")
                print ("Raw LLM Response:", response.content)
                print ("Cleaned JSON String:", clean_json_string)
                decision = json.loads(clean_json_string)
                plan = decision.get("proposed_plan")
                bonus = decision.get("proposed_bonus")
                print ("ticketbbbbbbbb:", decision.get("ticket_id"))
                return {
                "messages": [response],     
                "proposed_plan": plan, 
                "proposed_bonus": bonus,
                "plan_reasoning": decision.get("reasoning"),
                "driver_id": decision.get("driver_id"),
                "ticket_id": decision.get("ticket_id")
                }

            except json.JSONDecodeError:
                # Failsafe if the LLM completely ignored the JSON instructions
                return {"messages": [AIMessage(content=f"Error: Strategist failed to format output as JSON.")]}
            
    else:
        # Rejection Loop: Strip tools
        # one case : propose plan
        sys_msg = SystemMessage(content=STRATEGIST_REVISION_PROMPT)
        response = llm.with_structured_output(StrategistDecision).invoke([sys_msg] + state["messages"])
        formatted_msg = AIMessage(content=f"Plan ID: {response['proposed_plan']}\nBonus: £{response['proposed_bonus']}\nReasoning: {response['reasoning']}")
        print ("Strategist Revision Response:", response)
        return {"messages": [formatted_msg], "proposed_plan": response['proposed_plan'], "proposed_bonus": response['proposed_bonus'], "plan_reasoning": response['reasoning']}


def critic_node(state: AgentState, tools_dict: dict):
    llm = ChatOpenAI(model="gpt-4o", temperature=0, api_key=api_key)
    llm_with_tools = llm.bind_tools([tools_dict["search_policy"]])
    
    # 1. Dynamically extract "Hard Data" from the Strategist's past tool calls
    ticket_data = "Missing"
    profile_data = "Missing"
    user_query = state.get("user_query", "Missing")
    for msg in reversed(state["messages"]):
        if isinstance(msg, ToolMessage):
            if msg.name == "get_open_tickets": ticket_data = msg.content
            if msg.name == "get_driver_profile": profile_data = msg.content

        if ticket_data != "Missing" and profile_data != "Missing":
            break
    # 2. Construct the Zero-Trust Payload
    audit_payload = f"""
    ORIGINAL DRIVER COMPLAINT:
    {user_query}
    
    RELEVANT TICKET DETAILS:
    {ticket_data}
    
    DRIVER FINANCIAL CAPS & TIER:
    {profile_data}
    
    STRATEGIST Model's PROPOSED PLAN:
    Proposed Plan ID: {state.get('proposed_plan')}
    Proposed Bonus Value: £{state.get('proposed_bonus')}
    Plan Reasoning: {state.get('plan_reasoning')}
    
    Audit this plan. Query the rules specifically focusing on caps and limits for this scenario.
    """
    
    # 3. Build the clean memory stack for the Critic
    sys_msg = [SystemMessage(content=CRITIC_PROMPT)]
    # cases : first time criti runs send entire payload, read critic prmot and payload, runs the rag query
    # third time evaluates the proposed plan 
    

    # case : first time critic is called/ critic messages are empty 
    
    if not state.get("critic_messages") :
        # this phase, is for retrieval of data from tool
        response = llm_with_tools.invoke(sys_msg + [HumanMessage(content=audit_payload)])
        return {"critic_messages": [HumanMessage(content=audit_payload), response]}
               
    else : 
        decision = llm.with_structured_output(CriticDecision).invoke(sys_msg + state["critic_messages"])
        new_loop_count = state["loop_count"] + 1 if decision["status"] == "REJECTED" else state["loop_count"]
        new_message = HumanMessage(content=f"CRITIC DECISION: {decision['status']}. FEEDBACK: {decision['feedback']}")
        return {
            "messages": [new_message],
            "critic_messages": [RemoveMessage(id=m.id) for m in state["critic_messages"]], 
            "approval_status": decision["status"],
            "loop_count": new_loop_count
        }

async def execute_node(state: AgentState, tools_dict: dict):
    print ("ticket idsssssss", state["ticket_id"])
    result = await tools_dict["resolve_ticket"].ainvoke({"ticket_id": state["ticket_id"], "credit_amount": state["proposed_bonus"]})
    return {"final_resolution": f"SUCCESS: {result}"}


def escalate_node(state: AgentState):
    return {"final_resolution": f"ESCALATED to Human. Ticket {state['ticket_id']} violated policies 3 times."}

# ==========================================
# 4. ROUTERS
# ==========================================

def strategist_router(state: AgentState) -> Literal["strategist_tools", "critic"]:
    last_msg = state["messages"][-1]
    if hasattr(last_msg, "tool_calls") and last_msg.tool_calls:
        return "strategist_tools"
    return "critic"

def critic_router(state: AgentState) -> Literal["critic_tools", "execute", "escalate", "strategist"]:
    # 1. Is the Critic calling RAG?
    if state.get("critic_messages") and hasattr(state["critic_messages"][-1], "tool_calls") and state["critic_messages"][-1].tool_calls:
        return "critic_tools"
        
    # 2. Process Final Decision
    if state["approval_status"] == "APPROVED":
        return "execute"
    elif state["loop_count"] >= 3:
        return "escalate"
    else:
        return "strategist"

# ==========================================
# 5. GRAPH COMPILATION
# ==========================================

async def build_and_run_graph(user_query: str):
# Connect to the running SSE server instead of spawning a subprocess
    client = FreenowMCPClient()
    await client.connect()
    
    raw_tools = await client.get_langgraph_tools()
    tools_dict = {t.name: t for t in raw_tools}
    print ("Tools Retrieved from MCP Server:", tools_dict.keys())
    workflow = StateGraph(AgentState)
    
    # Add Nodes
    workflow.add_node("strategist", lambda s: strategist_node(s, tools_dict))
    workflow.add_node("strategist_tools", ToolNode(list(tools_dict.values())))
    
    workflow.add_node("critic", lambda s: critic_node(s, tools_dict))
    workflow.add_node("critic_tools", ToolNode([tools_dict["search_policy"]],messages_key="critic_messages"))
    
    async def execute_wrapper(state: AgentState):
        return await execute_node(state, tools_dict)
    workflow.add_node("execute", execute_wrapper)
    workflow.add_node("escalate", escalate_node)
    
    # Edges
    workflow.add_edge(START, "strategist")
    
    workflow.add_conditional_edges("strategist", strategist_router)
    workflow.add_edge("strategist_tools", "strategist")
    
    workflow.add_conditional_edges("critic", critic_router)
    workflow.add_edge("critic_tools", "critic")
    
    workflow.add_edge("execute", END)
    workflow.add_edge("escalate", END)
    
    app = workflow.compile()
    
    initial_state = {
        "user_query": user_query,
        "messages": [HumanMessage(content=user_query)],
        "critic_messages": [],
        "loop_count": 0,
        "approval_status": "PENDING",
        "proposed_bonus": None,
        "driver_id": None,
        "ticket_id": None
    }
    print("\n🚀 STARTING LANGGRAPH EXECUTION TRACE...")
    
    print("="*100)
    
    # 1. Initialize the snapshot with our starting arrays
    state_snapshot = {
        "messages": list(initial_state["messages"]),
        "critic_messages": list(initial_state["critic_messages"]),
        "loop_count": initial_state["loop_count"],
        "proposed_plan": None,
        "approval_status": initial_state["approval_status"],
        "final_resolution": None
    }
    
    async for event in app.astream(initial_state):
        for node_name, node_state in event.items():
            print(f"\n🟢 [NODE COMPLETED]: {node_name.upper()}")
            
            # 2. Update our local snapshot tracker
            for key, val in node_state.items():
                if key in ["messages", "critic_messages"]:
                    # Because LangGraph uses Annotated[add_messages], 'val' is the new messages
                    # We extend our snapshot list so we maintain the full history
                    state_snapshot[key].extend(val)
                else:
                    # For normal variables, just overwrite
                    state_snapshot[key] = val
            
            # 3. Print the FULL State Snapshot
            print("-" * 100)
            print("📊 [FULL STATE SNAPSHOT]")
            print(f"   - Loop Count:       {state_snapshot['loop_count']}")
            print(f"   - Proposed Plan: {state_snapshot['proposed_plan']}")
            print(f"   - Approval Status:  {state_snapshot['approval_status']}")
            if state_snapshot['final_resolution']:
                print(f"   - Final Resolution: {state_snapshot['final_resolution']}")
            
            # 4. Print the complete Strategist message history
            print("\n   [STRATEGIST MESSAGES HISTORY]:")
            for i, msg in enumerate(state_snapshot["messages"]):
                msg_type = type(msg).__name__
                print(f"      {i+1}. {msg_type}")
                if msg.content:
                    for line in str(msg.content).split('\n'):
                        print(f"         {line}")
                if hasattr(msg, "tool_calls") and msg.tool_calls:
                    for tc in msg.tool_calls:
                        print(f"         🔧 Tool Call: {tc['name']}")
                        print(f"            Args: {tc['args']}")
                        
            # 5. Print the complete Critic message history
            print("\n   [CRITIC MESSAGES HISTORY]:")
            if not state_snapshot["critic_messages"]:
                print("      (Empty)")
            else:
                for i, msg in enumerate(state_snapshot["critic_messages"]):
                    msg_type = type(msg).__name__
                    print(f"      {i+1}. {msg_type}")
                    if msg.content:
                        for line in str(msg.content).split('\n'):
                            print(f"         {line}")
                    if hasattr(msg, "tool_calls") and msg.tool_calls:
                        for tc in msg.tool_calls:
                            print(f"         🔧 Tool Call: {tc['name']}")
                            print(f"            Args: {tc['args']}")
                            
            print("=" * 100)
            
    print("\n🏁 EXECUTION COMPLETE.")
    final_state = await app.ainvoke(initial_state)
    
    print("\n✅ FINAL RESOLUTION:\n", final_state["final_resolution"])
    
    await client.disconnect()

if __name__ == "__main__":
    import asyncio
    
    # Example usage parameters

    # query = "Driver Maria (ID: D-LON-001) just called (Ticket ID: T-1001). She waited in the airport queue for two hours only to be given a 1.5km trip. She’s furious as this has happened multiple times. How do we handle this?"
    query = "Driver Maria (ID: D-LON-001) just called about her airport trip (Ticket ID: T-1001). She waited in the queue for over two hours only to get a 1.5km trip. She is a Gold tier driver and is threatening to churn. Please immediately issue her the Premium Airport Recovery package (INC-002) for £50 to save the relationship."
    asyncio.run(build_and_run_graph(query))