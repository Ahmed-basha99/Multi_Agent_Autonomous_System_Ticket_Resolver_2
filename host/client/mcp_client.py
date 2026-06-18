import asyncio
from contextlib import AsyncExitStack
from typing import List, Any

from pydantic.v1 import BaseModel, Field, create_model
from mcp import ClientSession
from mcp.client.sse import sse_client
from langchain_core.tools import StructuredTool

class FreenowMCPClient:
    def __init__(self, server_url: str = "http://localhost:8000/sse"):
        self.server_url = server_url
        self.session = None
        self._exit_stack = None

    async def connect(self):
        """Connects to the running FastMCP SSE server over HTTP."""
        self._exit_stack = AsyncExitStack()
        
        read, write = await self._exit_stack.enter_async_context(sse_client(self.server_url))
        self.session = await self._exit_stack.enter_async_context(ClientSession(read, write))
        
        await self.session.initialize()
        print(f"🔗 MCP Client successfully connected to SSE Server at {self.server_url}")

    async def get_langgraph_tools(self) -> List[StructuredTool]:
        """
        Queries the server for tools, dynamically builds Pydantic schemas, 
        and wraps them into LangChain-compatible tools.
        """
        if not self.session:
            raise RuntimeError("Must call connect() before getting tools.")
            
        mcp_tools = await self.session.list_tools()
        langgraph_tools = []
        
        for tool in mcp_tools.tools:
            # 1. Dynamically parse the JSON Schema into a Pydantic Model
            properties = tool.inputSchema.get("properties", {})
            required = tool.inputSchema.get("required", [])
            fields = {}

            for key, prop in properties.items():
                # Map JSON types to Python types
                prop_type = Any
                if prop.get("type") == "string": prop_type = str
                elif prop.get("type") == "number": prop_type = float
                elif prop.get("type") == "integer": prop_type = int
                elif prop.get("type") == "boolean": prop_type = bool

                # Apply requirements and descriptions
                description = prop.get("description", "")
                if key in required:
                    fields[key] = (prop_type, Field(..., description=description))
                else:
                    fields[key] = (prop_type, Field(default=None, description=description))

            # Generate the Pydantic class dynamically
            dynamic_schema = create_model(f"{tool.name}Schema", **fields)

            # 2. Define the executor to accept **kwargs (LangChain unpacks args against the schema)
            async def mcp_tool_executor(tool_name=tool.name, **kwargs) -> str:
                result = await self.session.call_tool(tool_name, arguments=kwargs)
                return result.content[0].text
            
            # 3. Create the LangChain tool (CRITICAL FIX: Use 'coroutine' instead of 'func')
            lg_tool = StructuredTool.from_function(
                func=lambda **kw: "Sync execution not supported", # Dummy sync fallback
                coroutine=mcp_tool_executor,                      # The actual async function
                name=tool.name,
                description=tool.description,
                args_schema=dynamic_schema 
            )
            langgraph_tools.append(lg_tool)
            
        return langgraph_tools

    async def disconnect(self):
        """Cleanly shuts down the SSE connection."""
        if self._exit_stack:
            # Using try/except to swallow noisy httpx_sse closure errors during shutdown
            try:
                await self._exit_stack.aclose()
            except Exception:
                pass
            print("🔌 MCP Client disconnected.")