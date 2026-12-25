from fastapi import FastAPI

app = FastAPI(title="Detection & Sensor Fusion Pipeline")

@app.get("/health")
def health():
    return {"status": "HEALTHY", "service": "detection-pipeline"}
