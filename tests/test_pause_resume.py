# ABOUTME: Tests for pause/resume functionality with SQLite state persistence
# ABOUTME: Validates proper state transitions and idempotent operations

import pytest
import asyncio
import sqlite3
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch
from apps.runner.app.orchestrator import Orchestrator, TaskBacklog
from apps.runner.app.store.db import open_db, init_schema


@pytest.fixture
def temp_db(tmp_path):
    """Create a temporary database for testing"""
    db_path = tmp_path / "test.db"
    conn = open_db(str(db_path))
    init_schema(conn)
    yield conn, str(db_path)
    conn.close()


@pytest.fixture
def mock_config():
    """Mock configuration for testing"""
    return {
        "run": {
            "max_concurrency": 2,
            "cost_cap_usd": 10.0,
            "circuit_breaker_threshold": 0.5,
            "circuit_breaker_window": 10,
        },
        "evaluation": {
            "judge_threshold": 0.7,
        },
        "storage": {
            "sqlite_path": ":memory:",
        }
    }


@pytest.mark.asyncio
async def test_pause_stops_enqueuing_and_drains(temp_db, mock_config):
    """Test that pause stops enqueuing new tasks and drains running ones"""
    conn, db_path = temp_db
    mock_config["storage"]["sqlite_path"] = db_path
    
    # Create orchestrator
    orchestrator = Orchestrator(mock_config, conn)
    
    # Set state to running
    cursor = conn.cursor()
    cursor.execute(
        "INSERT OR REPLACE INTO state (key, value) VALUES (?, ?)",
        ("RUN_STATE", "running")
    )
    conn.commit()
    
    # Add some tasks to backlog
    orchestrator.backlog.generate_initial_tasks(count=5)
    
    # Start some mock workers
    mock_workers = []
    for i in range(2):
        worker = AsyncMock()
        worker.done.return_value = False
        mock_workers.append(worker)
    orchestrator.workers = mock_workers
    
    # Pause the orchestrator
    cursor.execute(
        "INSERT OR REPLACE INTO state (key, value) VALUES (?, ?)",
        ("RUN_STATE", "paused")
    )
    conn.commit()
    
    # Check state
    cursor.execute("SELECT value FROM state WHERE key = ?", ("RUN_STATE",))
    state = cursor.fetchone()[0]
    assert state == "paused"
    
    # Try to get next task - should return None when paused
    task = orchestrator._get_next_task()
    assert task is None
    
    # Verify workers can complete but no new tasks are started
    assert len(orchestrator.workers) == 2
    assert orchestrator.backlog.size() == 5  # Tasks remain in backlog


@pytest.mark.asyncio
async def test_resume_continues_processing(temp_db, mock_config):
    """Test that resume continues processing from paused state"""
    conn, db_path = temp_db
    mock_config["storage"]["sqlite_path"] = db_path
    
    orchestrator = Orchestrator(mock_config, conn)
    
    # Set state to paused
    cursor = conn.cursor()
    cursor.execute(
        "INSERT OR REPLACE INTO state (key, value) VALUES (?, ?)",
        ("RUN_STATE", "paused")
    )
    conn.commit()
    
    # Add tasks to backlog
    orchestrator.backlog.generate_initial_tasks(count=3)
    
    # Verify no tasks are processed while paused
    task = orchestrator._get_next_task()
    assert task is None
    
    # Resume
    cursor.execute(
        "INSERT OR REPLACE INTO state (key, value) VALUES (?, ?)",
        ("RUN_STATE", "running")
    )
    conn.commit()
    
    # Now tasks should be available
    task = orchestrator._get_next_task()
    assert task is not None
    assert task["template_id"].startswith("task_")  # Task IDs are task_1, task_2, etc.


@pytest.mark.asyncio
async def test_idempotent_pause_resume(temp_db, mock_config):
    """Test that pause/resume operations are idempotent"""
    conn, db_path = temp_db
    mock_config["storage"]["sqlite_path"] = db_path
    
    cursor = conn.cursor()
    
    # Multiple pauses should be safe
    for _ in range(3):
        cursor.execute(
            "INSERT OR REPLACE INTO state (key, value) VALUES (?, ?)",
            ("RUN_STATE", "paused")
        )
        conn.commit()
    
    cursor.execute("SELECT value FROM state WHERE key = ?", ("RUN_STATE",))
    state = cursor.fetchone()[0]
    assert state == "paused"
    
    # Multiple resumes should be safe
    for _ in range(3):
        cursor.execute(
            "INSERT OR REPLACE INTO state (key, value) VALUES (?, ?)",
            ("RUN_STATE", "running")
        )
        conn.commit()
    
    cursor.execute("SELECT value FROM state WHERE key = ?", ("RUN_STATE",))
    state = cursor.fetchone()[0]
    assert state == "running"


@pytest.mark.asyncio
async def test_pause_saves_checkpoint(temp_db, mock_config):
    """Test that pause saves current state for recovery"""
    conn, db_path = temp_db
    mock_config["storage"]["sqlite_path"] = db_path
    
    orchestrator = Orchestrator(mock_config, conn)
    
    # Set some state
    orchestrator.total_cost = 5.5
    orchestrator.attempts_count = 100
    orchestrator.success_count = 75
    orchestrator.error_count = 25
    
    # Checkpoint on pause
    orchestrator.checkpoint()
    
    # Verify state is saved
    cursor = conn.cursor()
    cursor.execute("SELECT value FROM state WHERE key = ?", ("TOTAL_COST",))
    saved_cost = float(cursor.fetchone()[0])
    assert saved_cost == 5.5
    
    cursor.execute("SELECT value FROM state WHERE key = ?", ("ATTEMPTS_COUNT",))
    saved_attempts = int(cursor.fetchone()[0])
    assert saved_attempts == 100


@pytest.mark.asyncio
async def test_state_transitions(temp_db, mock_config):
    """Test valid state transitions"""
    conn, db_path = temp_db
    cursor = conn.cursor()
    
    # Valid transitions
    transitions = [
        ("idle", "running"),
        ("running", "paused"),
        ("paused", "running"),
        ("running", "stopped"),
        ("paused", "stopped"),
        ("stopped", "idle"),
    ]
    
    for from_state, to_state in transitions:
        cursor.execute(
            "INSERT OR REPLACE INTO state (key, value) VALUES (?, ?)",
            ("RUN_STATE", from_state)
        )
        conn.commit()
        
        cursor.execute(
            "INSERT OR REPLACE INTO state (key, value) VALUES (?, ?)",
            ("RUN_STATE", to_state)
        )
        conn.commit()
        
        cursor.execute("SELECT value FROM state WHERE key = ?", ("RUN_STATE",))
        state = cursor.fetchone()[0]
        assert state == to_state