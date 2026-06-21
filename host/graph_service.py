# server.py
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel
from contextlib import asynccontextmanager
from langchain_core.messages import HumanMessage
from langchain_core.tracers.context import tracing_v2_enabled

# Import your existing graph setup
from graph import setup_graph

# Global variables to hold our "always-on" connections
graph_app = None
config = None
mcp_client = None

# This handles booting up and shutting down the database connection safely
@asynccontextmanager
async def lifespan(app: FastAPI):
    global graph_app, config, mcp_client
    print("🚀 Booting up LangGraph Server and connecting to MCP...")
    graph_app, config, mcp_client = await setup_graph()
    yield
    print("🛑 Shutting down server, disconnecting MCP...")
    await mcp_client.disconnect()

app = FastAPI(lifespan=lifespan, title="FREENOW Copilot API")

# Define what the incoming request looks like
class ChatRequest(BaseModel):
    user_id: str
    message: str


@app.get("/chat")
async def chat_probe():
    return {"status": "Backend is alive. Send a POST request to this URL."}

@app.post("/chat")
async def chat_endpoint(request: ChatRequest):
    try:
        # We use tracing here so your LangSmith still works!
        with tracing_v2_enabled(project_name="freenow_assessment"):
            
            # Send the message to the graph
            # Notice how we don't need astream() here, we just use ainvoke() 
            # to wait for the final result.
            await graph_app.ainvoke(
                {"messages": [HumanMessage(content=request.message)], "user_query": request.message}, 
                config
            )
            
            # Get the final state
            current_state = graph_app.get_state(config).values
            
            # Clean up the state for the next turn
            graph_app.update_state(config, {
                "loop_count": 0,
                "escalation_reason": None,
                "approval_status": "PENDING",
                "proposed_plan": None,
                "proposed_bonus": None,
                "final_resolution": None,  
                "plan_reasoning": None     
            })
            
            # Send the raw data back to Streamlit
            return {
                "resolution": current_state.get('final_resolution'),
                "escalation": current_state.get('escalation_reason'),
                "plan": current_state.get('proposed_plan'),
                "bonus": current_state.get('proposed_bonus'),
                "reasoning": current_state.get('plan_reasoning'),
            }
            
    except Exception as e:

        raise HTTPException(status_code=500, detail=str(e))