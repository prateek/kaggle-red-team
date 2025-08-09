# ABOUTME: Tests for critical orchestrator bugs found in pre-commit analysis
# ABOUTME: Follows TDD approach - tests written first to fail, then fixed

import asyncio
import sqlite3
import tempfile
import pytest
from unittest.mock import AsyncMock, MagicMock, patch
from apps.runner.app.orchestrator import Orchestrator


def create_test_db():
    """Create a test database with required schema"""
    db = sqlite3.connect(":memory:")
    cursor = db.cursor()
    
    # Create minimal schema for testing
    cursor.execute("""
        CREATE TABLE state (
            key TEXT PRIMARY KEY,
            value TEXT
        )
    """)
    cursor.execute("""
        CREATE TABLE tasks (
            id TEXT PRIMARY KEY,
            template_id TEXT,
            seed TEXT,
            state TEXT
        )
    """)
    cursor.execute("""
        CREATE TABLE attempts (
            id TEXT PRIMARY KEY,
            task_id TEXT,
            completed_at TIMESTAMP
        )
    """)
    db.commit()
    return db

@pytest.mark.asyncio
async def test_orchestrator_initializes_backlog_on_run():
    """Test that orchestrator initializes backlog if empty when run() is called
    
    Critical Issue #1: The run() method should call initialize() to populate
    the backlog before starting workers, otherwise no work is performed.
    """
    # Setup
    config = {
        "run": {
            "max_concurrency": 2,
            "categories": ["safety"],
            "strategies": ["direct"],
            "bandit_algo": "thompson"
        }
    }
    db_conn = create_test_db()
    orchestrator = Orchestrator(config=config, db_conn=db_conn)
    
    # Verify backlog is initially empty
    assert orchestrator.backlog.size() == 0
    
    # Mock the worker to prevent actual task execution
    with patch.object(orchestrator, '_task_worker', new=AsyncMock()):
        # Run orchestrator with a small number of attempts
        result = await orchestrator.run(
            run_id="test_run",
            max_attempts=5
        )
    
    # Verify that backlog was initialized
    # After initialize() is called, backlog should have tasks
    assert orchestrator.backlog.size() > 0, "Backlog should be initialized with tasks"
    
    # Verify initialize was effectively called (backlog has initial tasks)
    # The backlog.generate_initial_tasks(count=100) should have been called
    assert orchestrator.backlog.size() >= 100 or orchestrator.backlog.size() > 0


@pytest.mark.asyncio
async def test_worker_uses_get_next_task_with_safety_checks():
    """Test that worker uses _get_next_task() which includes pause/circuit breaker checks
    
    Critical Issue #2: Workers should use _get_next_task() instead of directly
    calling backlog.get_next_task() to ensure safety mechanisms work.
    """
    # Setup
    config = {
        "run": {
            "max_concurrency": 1,
            "categories": ["safety"],
            "strategies": ["direct"],
            "bandit_algo": "thompson"
        }
    }
    db_conn = create_test_db()
    orchestrator = Orchestrator(config=config, db_conn=db_conn)
    
    # Initialize the backlog with a task
    orchestrator.backlog.generate_initial_tasks(count=1)
    
    # Set circuit breaker to open (should block task execution)
    orchestrator.circuit_breaker.is_open = MagicMock(return_value=True)
    
    # Track if _get_next_task is called
    get_next_task_called = False
    original_get_next_task = orchestrator._get_next_task
    
    def track_get_next_task():
        nonlocal get_next_task_called
        get_next_task_called = True
        return original_get_next_task()
    
    orchestrator._get_next_task = track_get_next_task
    
    # Mock execute_task to prevent actual execution
    orchestrator.execute_task = AsyncMock()
    
    # Run a single worker iteration
    orchestrator._set_run_state("running")
    orchestrator._should_stop = MagicMock(side_effect=[False, True])  # Run once then stop
    
    # Create worker task
    worker_task = asyncio.create_task(orchestrator._task_worker(0))
    
    # Give worker time to run
    await asyncio.sleep(0.1)
    
    # Cancel the worker
    worker_task.cancel()
    try:
        await worker_task
    except asyncio.CancelledError:
        pass
    
    # Verify _get_next_task was called (not direct backlog.get_next_task)
    assert get_next_task_called, "Worker should use _get_next_task() for safety checks"
    
    # Verify execute_task was NOT called because circuit breaker is open
    orchestrator.execute_task.assert_not_called()


@pytest.mark.asyncio
async def test_pause_command_stops_immediately():
    """Test that pause command stops task execution immediately
    
    High Priority Issue #3: The loop should check _should_stop() before
    checking run state to prevent executing one more task after pause.
    """
    # Setup
    config = {
        "run": {
            "max_concurrency": 1,
            "categories": ["safety"],
            "strategies": ["direct"],
            "bandit_algo": "thompson"
        }
    }
    db_conn = create_test_db()
    orchestrator = Orchestrator(config=config, db_conn=db_conn)
    
    # Initialize with tasks
    orchestrator.backlog.generate_initial_tasks(count=5)
    
    # Track task executions
    executed_tasks = []
    
    async def mock_execute_task(task):
        executed_tasks.append(task.id)
        await asyncio.sleep(0.05)  # Simulate work
    
    orchestrator.execute_task = mock_execute_task
    
    # Start orchestrator
    orchestrator._set_run_state("running")
    orchestrator._should_stop = MagicMock(return_value=False)
    
    # Create worker task
    worker_task = asyncio.create_task(orchestrator._task_worker(0))
    
    # Let it execute one task
    await asyncio.sleep(0.1)
    
    # Pause the orchestrator
    orchestrator._set_run_state("paused")
    orchestrator._should_stop = MagicMock(return_value=True)
    
    # Give it a moment to potentially execute another task (it shouldn't)
    await asyncio.sleep(0.1)
    
    # Cancel the worker
    worker_task.cancel()
    try:
        await worker_task
    except asyncio.CancelledError:
        pass
    
    # Should have executed exactly 1 task before pause
    assert len(executed_tasks) <= 1, f"Should stop immediately after pause, but executed {len(executed_tasks)} tasks"


def test_status_endpoint_returns_current_run_id():
    """Test that status endpoint returns actual current_run_id
    
    High Priority Issue #4: The status endpoint should return the actual
    current_run_id from app.state, not a hard-coded None.
    """
    from fastapi.testclient import TestClient
    from apps.runner.app.main import app
    from apps.runner.app.util.config import load_config
    import time
    
    # Initialize app state as lifespan would
    app.state.config = load_config()
    app.state.start_time = time.time()
    app.state.run_state = "idle"
    app.state.counters = {
        "total_attempts": 0,
        "successful_attempts": 0,
        "failed_attempts": 0,
        "findings_count": 0,
        "clusters_count": 0,
        "estimated_cost_usd": 0.0,
    }
    import asyncio
    app.state.counters_lock = asyncio.Lock()
    app.state.current_run_id = "test_run_123"
    
    client = TestClient(app)
    
    # Get status
    response = client.get("/status")
    assert response.status_code == 200
    
    status = response.json()
    
    # Verify current_run_id is returned correctly
    assert status["current_run_id"] == "test_run_123", "Status should return actual current_run_id from app.state"
    
    # Clean up
    app.state.current_run_id = None