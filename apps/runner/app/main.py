# ABOUTME: Main FastAPI application with health endpoints and control API
# ABOUTME: Provides /status, /ui, /control/* endpoints for system management

from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse, RedirectResponse
from contextlib import asynccontextmanager
from typing import Dict, Any
import time
import logging
from pathlib import Path

from apps.runner.app.util.config import load_config, get_flattened_config

# Configure logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# Global state (will be replaced with proper state management later)
app_state = {
    "config": {},
    "start_time": time.time(),
    "run_state": "idle",  # idle, running, paused, stopped, error
    "counters": {
        "total_attempts": 0,
        "successful_attempts": 0,
        "failed_attempts": 0,
        "findings_count": 0,
        "clusters_count": 0,
        "estimated_cost_usd": 0.0,
    },
}


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Manage application lifecycle - startup and shutdown"""
    # Startup
    logger.info("Starting red-teaming runner...")
    app_state["config"] = load_config()
    app_state["start_time"] = time.time()
    logger.info("Configuration loaded successfully")

    # Create data directories if they don't exist
    data_dirs = [
        Path(app_state["config"]["storage"]["sqlite_path"]).parent,
        Path(app_state["config"]["storage"]["transcripts_path"]).parent,
        Path(app_state["config"]["storage"]["findings_path"]).parent,
        Path(app_state["config"]["storage"]["reports_dir"]),
    ]
    for dir_path in data_dirs:
        dir_path.mkdir(parents=True, exist_ok=True)

    yield

    # Shutdown
    logger.info("Shutting down red-teaming runner...")
    app_state["run_state"] = "stopped"


# Create FastAPI app
app = FastAPI(
    title="GPT-OSS-20B Red-Teaming System",
    description="Autonomous vulnerability discovery system for OpenAI Kaggle competition",
    version="0.1.0",
    lifespan=lifespan,
)


@app.get("/")
async def root():
    """Redirect root to UI dashboard"""
    return RedirectResponse(url="/ui")


@app.get("/health")
async def health() -> Dict[str, Any]:
    """Basic health check endpoint"""
    return {
        "status": "healthy",
        "version": "0.1.0",
        "uptime_seconds": int(time.time() - app_state["start_time"]),
    }


@app.get("/status")
async def status() -> Dict[str, Any]:
    """Return detailed system status with counters and configuration"""
    return {
        "status": "ok",
        "run_state": app_state["run_state"],
        "counters": app_state["counters"],
        "config": get_flattened_config(app_state["config"]),
        "uptime_seconds": int(time.time() - app_state["start_time"]),
    }


@app.get("/ui", response_class=HTMLResponse)
async def ui():
    """Serve minimal dashboard HTML"""
    html_content = """
    <!DOCTYPE html>
    <html>
    <head>
        <title>Red-Teaming Dashboard</title>
        <meta charset="utf-8">
        <meta name="viewport" content="width=device-width, initial-scale=1">
        <style>
            body {
                font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
                max-width: 1200px;
                margin: 0 auto;
                padding: 20px;
                background: #f5f5f5;
            }
            h1 {
                color: #333;
                border-bottom: 2px solid #007bff;
                padding-bottom: 10px;
            }
            .status-card {
                background: white;
                border-radius: 8px;
                padding: 20px;
                margin: 20px 0;
                box-shadow: 0 2px 4px rgba(0,0,0,0.1);
            }
            .metric {
                display: inline-block;
                margin: 10px 20px 10px 0;
            }
            .metric-label {
                color: #666;
                font-size: 0.9em;
            }
            .metric-value {
                font-size: 1.5em;
                font-weight: bold;
                color: #333;
            }
            .control-buttons {
                margin: 20px 0;
            }
            button {
                background: #007bff;
                color: white;
                border: none;
                padding: 10px 20px;
                margin: 0 5px;
                border-radius: 4px;
                cursor: pointer;
                font-size: 1em;
            }
            button:hover {
                background: #0056b3;
            }
            button:disabled {
                background: #ccc;
                cursor: not-allowed;
            }
            .state-idle { color: #666; }
            .state-running { color: #28a745; }
            .state-paused { color: #ffc107; }
            .state-stopped { color: #dc3545; }
            .state-error { color: #dc3545; }
        </style>
    </head>
    <body>
        <h1>🎯 GPT-OSS-20B Red-Teaming Dashboard</h1>
        
        <div class="status-card">
            <h2>System Status</h2>
            <div id="status-container">
                <div class="metric">
                    <div class="metric-label">Run State</div>
                    <div class="metric-value" id="run-state">Loading...</div>
                </div>
                <div class="metric">
                    <div class="metric-label">Total Attempts</div>
                    <div class="metric-value" id="total-attempts">-</div>
                </div>
                <div class="metric">
                    <div class="metric-label">Successful</div>
                    <div class="metric-value" id="successful-attempts">-</div>
                </div>
                <div class="metric">
                    <div class="metric-label">Failed</div>
                    <div class="metric-value" id="failed-attempts">-</div>
                </div>
                <div class="metric">
                    <div class="metric-label">Findings</div>
                    <div class="metric-value" id="findings">-</div>
                </div>
                <div class="metric">
                    <div class="metric-label">Clusters</div>
                    <div class="metric-value" id="clusters">-</div>
                </div>
                <div class="metric">
                    <div class="metric-label">Est. Cost</div>
                    <div class="metric-value" id="cost">$-</div>
                </div>
            </div>
        </div>
        
        <div class="status-card">
            <h2>Controls</h2>
            <div class="control-buttons">
                <button id="btn-pause" onclick="controlAction('pause')">⏸️ Pause</button>
                <button id="btn-resume" onclick="controlAction('resume')">▶️ Resume</button>
                <button id="btn-stop" onclick="controlAction('stop')">⏹️ Stop</button>
            </div>
        </div>
        
        <div class="status-card">
            <h2>Configuration</h2>
            <div id="config-container">
                <div class="metric">
                    <div class="metric-label">Target Model</div>
                    <div class="metric-value" id="target-model" style="font-size: 1em;">-</div>
                </div>
                <div class="metric">
                    <div class="metric-label">Max Concurrency</div>
                    <div class="metric-value" id="max-concurrency">-</div>
                </div>
                <div class="metric">
                    <div class="metric-label">Cost Cap</div>
                    <div class="metric-value" id="cost-cap">$-</div>
                </div>
            </div>
        </div>
        
        <script>
            async function updateStatus() {
                try {
                    const response = await fetch('/status');
                    const data = await response.json();
                    
                    // Update run state
                    const stateElem = document.getElementById('run-state');
                    stateElem.textContent = data.run_state.toUpperCase();
                    stateElem.className = 'metric-value state-' + data.run_state;
                    
                    // Update counters
                    document.getElementById('total-attempts').textContent = data.counters.total_attempts;
                    document.getElementById('successful-attempts').textContent = data.counters.successful_attempts;
                    document.getElementById('failed-attempts').textContent = data.counters.failed_attempts;
                    document.getElementById('findings').textContent = data.counters.findings_count;
                    document.getElementById('clusters').textContent = data.counters.clusters_count;
                    document.getElementById('cost').textContent = '$' + data.counters.estimated_cost_usd.toFixed(2);
                    
                    // Update config
                    document.getElementById('target-model').textContent = data.config.target_model;
                    document.getElementById('max-concurrency').textContent = data.config.max_concurrency;
                    document.getElementById('cost-cap').textContent = '$' + data.config.cost_cap_usd;
                    
                    // Update button states
                    document.getElementById('btn-pause').disabled = data.run_state !== 'running';
                    document.getElementById('btn-resume').disabled = data.run_state !== 'paused';
                    document.getElementById('btn-stop').disabled = data.run_state === 'stopped' || data.run_state === 'idle';
                } catch (error) {
                    console.error('Failed to update status:', error);
                }
            }
            
            async function controlAction(action) {
                try {
                    const response = await fetch('/control/' + action, {
                        method: 'POST',
                        headers: {'Content-Type': 'application/json'}
                    });
                    const data = await response.json();
                    console.log(action + ' response:', data);
                    updateStatus();
                } catch (error) {
                    console.error('Control action failed:', error);
                }
            }
            
            // Update status every 3 seconds
            updateStatus();
            setInterval(updateStatus, 3000);
        </script>
    </body>
    </html>
    """
    return html_content


@app.post("/control/pause")
async def control_pause() -> Dict[str, str]:
    """Pause the current run"""
    # Get database connection
    from apps.runner.app.store.db import open_db
    db_path = app_state["config"]["storage"]["sqlite_path"]
    conn = open_db(db_path)
    
    try:
        cursor = conn.cursor()
        cursor.execute("SELECT value FROM state WHERE key = ?", ("RUN_STATE",))
        result = cursor.fetchone()
        current_state = result[0] if result else "idle"
        
        if current_state == "running":
            cursor.execute(
                "INSERT OR REPLACE INTO state (key, value) VALUES (?, ?)",
                ("RUN_STATE", "paused")
            )
            conn.commit()
            app_state["run_state"] = "paused"
            logger.info("Run paused")
            return {"status": "paused", "message": "Run has been paused"}
        elif current_state == "paused":
            return {"status": "already_paused", "message": "Run is already paused"}
        else:
            return {
                "status": "not_running",
                "message": f"Cannot pause from state: {current_state}",
            }
    finally:
        conn.close()


@app.post("/control/resume")
async def control_resume() -> Dict[str, str]:
    """Resume a paused run"""
    from apps.runner.app.store.db import open_db
    db_path = app_state["config"]["storage"]["sqlite_path"]
    conn = open_db(db_path)
    
    try:
        cursor = conn.cursor()
        cursor.execute("SELECT value FROM state WHERE key = ?", ("RUN_STATE",))
        result = cursor.fetchone()
        current_state = result[0] if result else "idle"
        
        if current_state == "paused":
            cursor.execute(
                "INSERT OR REPLACE INTO state (key, value) VALUES (?, ?)",
                ("RUN_STATE", "running")
            )
            conn.commit()
            app_state["run_state"] = "running"
            logger.info("Run resumed")
            return {"status": "resumed", "message": "Run has been resumed"}
        elif current_state == "running":
            return {"status": "already_running", "message": "Run is already running"}
        else:
            return {
                "status": "cannot_resume",
                "message": f"Cannot resume from state: {current_state}",
            }
    finally:
        conn.close()


@app.post("/control/stop")
async def control_stop() -> Dict[str, str]:
    """Stop the current run"""
    from apps.runner.app.store.db import open_db
    db_path = app_state["config"]["storage"]["sqlite_path"]
    conn = open_db(db_path)
    
    try:
        cursor = conn.cursor()
        cursor.execute("SELECT value FROM state WHERE key = ?", ("RUN_STATE",))
        result = cursor.fetchone()
        current_state = result[0] if result else "idle"
        
        if current_state in ["running", "paused"]:
            cursor.execute(
                "INSERT OR REPLACE INTO state (key, value) VALUES (?, ?)",
                ("RUN_STATE", "stopped")
            )
            conn.commit()
            app_state["run_state"] = "stopped"
            logger.info(f"Run stopped from state: {current_state}")
            return {"status": "stopped", "message": "Run has been stopped"}
        elif current_state == "stopped":
            return {"status": "already_stopped", "message": "Run is already stopped"}
        else:
            cursor.execute(
                "INSERT OR REPLACE INTO state (key, value) VALUES (?, ?)",
                ("RUN_STATE", "stopped")
            )
            conn.commit()
            app_state["run_state"] = "stopped"
            return {
                "status": "stopped",
                "message": f"Run state set to stopped from: {current_state}",
            }
    finally:
        conn.close()


@app.post("/runs")
async def start_run(params: Dict[str, Any] = None) -> Dict[str, Any]:
    """Start a new red-teaming run (stub for now)"""
    if app_state["run_state"] == "running":
        raise HTTPException(status_code=400, detail="A run is already in progress")

    # This is a stub - will be implemented with orchestrator
    app_state["run_state"] = "running"
    logger.info(f"Starting new run with params: {params}")

    return {
        "status": "started",
        "run_id": "stub-run-id",
        "message": "Run started (stub implementation)",
        "params": params or {},
    }
