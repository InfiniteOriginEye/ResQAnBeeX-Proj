import os
import sys
import uvicorn

# Add service directory to Python path
service_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "services", "ai-geo-service")
sys.path.insert(0, service_path)

if __name__ == "__main__":
    print("=" * 60)
    print("  Starting ResQAnBeeX — Swarm Command & Control (SC&C)")
    print("  Unified Autonomous Drone Rescue Platform")
    print("=" * 60)
    print("  >> Host: http://127.0.0.1:8000")
    print("  >> Web Consoles: http://127.0.0.1:8000/")
    print("  >> API Docs:     http://127.0.0.1:8000/docs")
    print("  >> System Status: http://127.0.0.1:8000/api/v1/system/status")
    print("=" * 60)
    uvicorn.run("app.server:app", host="127.0.0.1", port=8000, reload=False, log_level="info")
