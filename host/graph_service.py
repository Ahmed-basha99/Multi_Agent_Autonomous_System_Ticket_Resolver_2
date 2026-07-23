from fastapi import FastAPI, HTTPException
from pydantic import BaseModel
from contextlib import asynccontextmanager
from langchain_core.messages import HumanMessage
from client.mcp_client import RideShareCoMCPClient
from host.agent.bot import RideShareCoCopilot
import traceback

copilot = None
# this is hard coded for now. This would lead to all users sharing them same state
# which is not the intended behaviour. Since this is only a mock/demo project, that suffcies.
# config = {"configurable": {"thread_id": "rideshareco_session_1"}}

@asynccontextmanager
async def lifespan(app: FastAPI):
    global copilot
    print("Booting up LangGraph Server and connecting to MCP...")
    mcp_client = RideShareCoMCPClient()
    copilot = RideShareCoCopilot(mcp_client)
    await copilot.initialize()
    yield
    print("Shutting down server, disconnecting MCP...")
    await copilot.mcp_client.disconnect()

app = FastAPI(lifespan=lifespan, title="FREENOW Copilot API")

class ChatRequest(BaseModel): 
    user_id: str
    message: str

@app.get("/chat")
async def chat_probe():
    return {"status": "Server is alive"}

@app.post("/chat")
async def chat_endpoint(request: ChatRequest):
    try:            
        config = {"configurable": {"thread_id": request.user_id}}
        copilot.initialize_state_if_empty(config)

        await copilot.app.ainvoke(
            {"messages": [HumanMessage(content=request.message)], "user_query": request.message}, 
            config
        )
        
        current_state = copilot.app.get_state(config).values
        
        # message history not included in this reset
        
        copilot.app.update_state(config, {
            "loop_count": 0,
            "proposed_plan": None,
            "proposed_bonus": None,
            "plan_reasoning": None,   
            "approval_status": "PENDING",
            "final_resolution": None,
            "error_count" : 0,
            "escalation_reason": None
        })
        
        return {
            "resolution": current_state.get('final_resolution'),
            "escalation": current_state.get('escalation_reason'),
            "plan": current_state.get('proposed_plan'),
            "bonus": current_state.get('proposed_bonus'),
            "reasoning": current_state.get('plan_reasoning'),
        }
            
    except Exception as e:
        print("\n--- ERROR TRACEBACK ---")
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=str(e)) 