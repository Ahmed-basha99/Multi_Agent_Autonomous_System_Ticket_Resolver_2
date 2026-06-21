# server.py
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel
from contextlib import asynccontextmanager
from langchain_core.messages import HumanMessage
from langchain_core.tracers.context import tracing_v2_enabled
from host.graph import setup_graph
import traceback
graph_app = None
config = None
mcp_client = None

@asynccontextmanager
async def lifespan(app: FastAPI):
    global graph_app, config, mcp_client
    print("Booting up LangGraph Server and connecting to MCP...")
    graph_app, config, mcp_client = await setup_graph()
    yield
    print("Shutting down server, disconnecting MCP...")
    await mcp_client.disconnect()

app = FastAPI(lifespan=lifespan, title="FREENOW Copilot API")

class ChatRequest(BaseModel):
    user_id: str
    message: str


@app.get("/chat")
async def chat_probe():
    return {"status": "Server is a live"}

@app.post("/chat")
async def chat_endpoint(request: ChatRequest):
    try:
        with tracing_v2_enabled(project_name="freenow_assessment"):
            
            await graph_app.ainvoke(
                {"messages": [HumanMessage(content=request.message)], "user_query": request.message}, 
                config
            )
            
            current_state = graph_app.get_state(config).values
            
            graph_app.update_state(config, {
                "loop_count": 0,
                "proposed_plan": None,
                "proposed_bonus": None,
                "plan_reasoning": None  ,   
                "approval_status": "PENDING",
                "final_resolution": None,
                "error_count" : 0,
                "escalation_reason": None
            })
            
            # Send response data back to Streamlit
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
        print("-----------------------\n")
        raise HTTPException(status_code=500, detail=str(e))