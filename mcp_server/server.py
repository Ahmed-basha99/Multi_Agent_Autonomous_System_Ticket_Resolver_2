import os
import sys
import json
import duckdb
import faiss
import numpy as np
from openai import OpenAI
from mcp.server.fastmcp import FastMCP
from datetime import datetime
from external_services.incentive_service_mock import IncentiveService

mcp = FastMCP("Freenow Data Server")

script_dir = os.path.dirname(os.path.abspath(__file__))
project_root = os.path.abspath(os.path.join(script_dir, '..'))
db_dir = os.path.join(project_root, 'data', 'db')

DB_PATH = os.path.join(db_dir, 'freenow.db')
FAISS_PATH = os.path.join(db_dir, 'policies.faiss')
CHUNKS_PATH = os.path.join(db_dir, 'policy_chunks.json')

incentive_service = IncentiveService()

try:
    vector_index = faiss.read_index(FAISS_PATH)
    with open(CHUNKS_PATH, 'r') as f:
        policy_chunks = json.load(f)
except Exception as e:
    sys.stderr.write(f"FATAL: Failed to load databases. Did you run init_data.py first? Error: {e}\n")
    sys.exit(1)

def get_openai_client() -> OpenAI:
    api_key = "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"
    client = OpenAI(api_key=api_key)    
    return client

# MCP tools : 
@mcp.tool()
def get_driver_profile(driver_id: str) -> str:
    """
    Fetch structured profile data and financial retention history for a specific driver.
    """
    try:
        conn = duckdb.connect(DB_PATH, read_only=True)
        # print ("received driver id driver profile: mcp server-------------------------- ", driver_id)
        # 1. Fetch Basic Profile
        profile_result = conn.execute("SELECT * FROM profiles WHERE driver_id = ?", [driver_id]).fetchone()
        if not profile_result:
            return json.dumps({"error": f"Driver {driver_id} not found."})
            
        columns = [desc[0] for desc in conn.description]
        profile_dict = dict(zip(columns, profile_result))
        
        # We mock 'current time' here so the FREENOW static dataset works during the review.
        # In a real environment: simulated_now = datetime.now()
        current_datetime = datetime(2026, 3, 21, 16, 1)
        print(current_datetime)
        # 2. Fetch the 24-Hour Rolling Count
        query_24h = """
            SELECT COUNT(*)
            FROM tickets 
            WHERE driver_id = ? 
              AND credit_awarded > 0
              AND strptime(timestamp, '%m/%d/%Y %H:%M') >= ? - INTERVAL 24 HOURS
              AND strptime(timestamp, '%m/%d/%Y %H:%M') <= ?
        """
        result_24h = conn.execute(query_24h, [driver_id, current_datetime, current_datetime]).fetchone()
        
        # 3. Fetch the Calendar Month Sum
        query_month = """
            SELECT SUM(credit_awarded)
            FROM tickets 
            WHERE driver_id = ? 
              AND credit_awarded > 0
              AND EXTRACT(month FROM strptime(timestamp, '%m/%d/%Y %H:%M')) = EXTRACT(month FROM ?)
              AND EXTRACT(year FROM strptime(timestamp, '%m/%d/%Y %H:%M')) = EXTRACT(year FROM ?)
        """
        result_month = conn.execute(query_month, [driver_id, current_datetime, current_datetime]).fetchone()
        
        # 4. Concat the results into the JSON
        profile_dict["immediate_credits_24h_window"] = result_24h[0] if result_24h[0] else 0
        profile_dict["global_monthly_cap_used_gbp"] = result_month[0] if result_month[0] else 0.0

        return json.dumps(profile_dict)
        
    except Exception as e:
        return json.dumps({"error": str(e)})
    finally:
        if 'conn' in locals(): conn.close()

@mcp.tool()
def get_open_tickets(driver_id: str) -> str:
    """
    Fetch all open support tickets for a specific driver. 
    Crucial for checking recent issues and complaints before drafting a plan.
    """
    try:
        conn = duckdb.connect(DB_PATH, read_only=True)
        # print ("received driver id: tickets mcp server-------------------------- ", driver_id)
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
def search_policy(query: str) -> str:
    """
    Search the FREENOW policy guidelines using semantic similarity.
    Input a natural language query describing the driver's situation to retrieve applicable rules.
    """
    print ("search policy ------------------------")
    threshold: float = 0.3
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
            print (f"Chunk ID: {chunk_id}, Score: {score:.4f}, Content: {policy_chunks[chunk_id][:60]}...")
        if not results:
            return json.dumps({"status": "No specific policy matched this query above the confidence threshold."})
            
        return json.dumps({"matched_policies": results})
        
    except Exception as e:
        return json.dumps({"error": f"Vector search failed: {str(e)}"})

@mcp.tool()
def get_eligible_incentives(city: str, loyalty_tier: str, tenure_months: int) -> str:
    """
    Queries the FREENOW Incentive Microservice to retrieve valid compensation packages.
    Pass the driver's current city, loyalty tier, and tenure to get their specific options.
    """
    print (tenure_months, loyalty_tier,city )
    try:
        # The Python service handles all the tier/tenure business logic
        result = incentive_service.get_available_incentives(city, loyalty_tier, tenure_months)
        return json.dumps(result)
    except Exception as e:
        return json.dumps({"error": f"Incentive Service failed: {str(e)}"})


@mcp.tool()
def resolve_ticket(ticket_id: str, credit_amount: float) -> str:
    """
    Closes an open support ticket and applies the approved financial credit.
    Call this ONLY after the compliance Critic has strictly APPROVED the compensation plan.
    """
    try:
        conn = duckdb.connect(DB_PATH, read_write=True)
        
        # Using actual current time for production readiness
        resolution_time = datetime.now()
        
        # Dropped the resolution message hack, just cleanly updating state, money, and time
        update_query = """
            UPDATE tickets 
            SET status = 'CLOSED', 
                credit_awarded_gbp = ?,
                timestamp = ?
            WHERE ticket_id = ? AND status = 'OPEN'
        """
        
        conn.execute(update_query, [credit_amount, resolution_time, ticket_id])
        
        changes = conn.execute("SELECT CHANGES()").fetchone()[0]
        if changes == 0:
            return json.dumps({"error": f"Ticket {ticket_id} not found or already closed."})
            
        # Overwrite the CSV file so changes persist for the reviewer
        CSV_PATH = os.path.join(project_root, 'support_tickets_clean.csv')
        conn.execute(f"COPY tickets TO '{CSV_PATH}' (HEADER, DELIMITER ',')")
        
        return json.dumps({
            "status": "SUCCESS", 
            "message": f"Ticket {ticket_id} closed at {resolution_time.strftime('%Y-%m-%d %H:%M:%S')}. £{credit_amount} applied."
        })
        
    except Exception as e:
        return json.dumps({"error": f"Database write failed: {str(e)}"})
    finally:
        if 'conn' in locals(): conn.close()


if __name__ == "__main__":
    # The server must run over stdio to comply with MCP specs
    mcp.run(transport="sse")