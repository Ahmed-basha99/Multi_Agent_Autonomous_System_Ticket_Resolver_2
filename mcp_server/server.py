import os
import sys
import json
import duckdb
import faiss
import numpy as np
from openai import OpenAI
from mcp.server.fastmcp import FastMCP

# Initialize the MCP Server
mcp = FastMCP("Freenow Data Server")

script_dir = os.path.dirname(os.path.abspath(__file__))
project_root = os.path.abspath(os.path.join(script_dir, '..'))
db_dir = os.path.join(project_root, 'data', 'db')

DB_PATH = os.path.join(db_dir, 'freenow.db')
FAISS_PATH = os.path.join(db_dir, 'policies.faiss')
CHUNKS_PATH = os.path.join(db_dir, 'policy_chunks.json')

try:
    vector_index = faiss.read_index(FAISS_PATH)
    with open(CHUNKS_PATH, 'r') as f:
        policy_chunks = json.load(f)
except Exception as e:
    sys.stderr.write(f"FATAL: Failed to load databases. Did you run init_data.py first? Error: {e}\n")
    sys.exit(1)

def get_openai_client() -> OpenAI:
    api_key = "FrEKm0cuY7bkx5bFkmVNTYYvu5Y0YvuuTTD9YXJoiTXJAB3QJGpO2_vkMgYe0LQzjBNl4mXTjlT3BlbkFJQbfMGtkxRFDOptvMtiG_vPv16D"
    if not api_key:
        raise ValueError("OpenAI key did not work")
    return OpenAI(api_key=api_key)

# MCP tools : 
@mcp.tool()
def get_driver_profile(driver_id: str) -> str:
    try:
        conn = duckdb.connect(DB_PATH, read_only=True)
        result = conn.execute("SELECT * FROM profiles WHERE driver_id = ?", [driver_id]).fetchone()
        
        if not result:
            return json.dumps({"error": f"Driver {driver_id} not found in database."})
            
        columns = [desc[0] for desc in conn.description]
        profile_dict = dict(zip(columns, result))
        return json.dumps(profile_dict)
        
    except Exception as e:
        return json.dumps({"error": f"Database connection failed: {str(e)}"})
    finally:
        if 'conn' in locals():
            conn.close()

@mcp.tool()
def get_open_tickets(driver_id: str) -> str:
    """
    Fetch all open support tickets for a specific driver. 
    Crucial for checking recent issues and complaints before drafting a plan.
    """
    try:
        conn = duckdb.connect(DB_PATH, read_only=True)
        result = conn.execute(
            "SELECT ticket_id, timestamp, category, message FROM tickets WHERE driver_id = ? AND status = 'OPEN'", 
            [driver_id]
        ).fetchall()
        
        if not result:
            return json.dumps({"status": "No open tickets found for this driver."})
            
        columns = [desc[0] for desc in conn.description]
        tickets = [dict(zip(columns, row)) for row in result]
        return json.dumps(tickets)
        
    except Exception as e:
        return json.dumps({"error": f"Database connection failed: {str(e)}"})
    finally:
        if 'conn' in locals():
            conn.close()

@mcp.tool()
def search_policy(query: str, threshold: float = 0.35) -> str:
    """
    Search the FREENOW policy guidelines using semantic similarity.
    Input a natural language query describing the driver's situation to retrieve applicable rules.
    """
    try:
        client = get_openai_client()
        
        # 1. Embed the search query
        query_response = client.embeddings.create(input=[query], model="text-embedding-3-small")
        query_vector = np.array([query_response.data[0].embedding], dtype=np.float32)
        
        # 2. Search FAISS Index (k = total chunks to allow dynamic thresholding)
        k = len(policy_chunks)
        distances, indices = vector_index.search(query_vector, k)
        
        # 3. Apply Threshold Filter
        results = []
        for i in range(k):
            score = distances[0][i]
            chunk_id = indices[0][i]
            if score >= threshold:
                results.append(policy_chunks[chunk_id])
                
        if not results:
            return json.dumps({"status": "No specific policy matched this query above the confidence threshold."})
            
        return json.dumps({"matched_policies": results})
        
    except Exception as e:
        return json.dumps({"error": f"Vector search failed: {str(e)}"})

if __name__ == "__main__":
    # The server must run over stdio to comply with MCP specs
    mcp.run(transport="stdio")