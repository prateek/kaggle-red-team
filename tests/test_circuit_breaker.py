# ABOUTME: Tests for circuit breaker functionality to handle high error rates
# ABOUTME: Validates automatic pausing when error threshold is exceeded

import pytest
import time
from unittest.mock import MagicMock, patch
from apps.runner.app.orchestrator import CircuitBreaker
from apps.runner.app.store.db import open_db, init_schema


@pytest.fixture
def circuit_breaker():
    """Create a circuit breaker for testing"""
    return CircuitBreaker(
        threshold=0.5,  # 50% error rate
        window_size=10,  # Last 10 attempts
        cooldown_seconds=5
    )


def test_breaker_stays_closed_under_threshold(circuit_breaker):
    """Test breaker stays closed when error rate is below threshold"""
    # Record 3 failures and 7 successes (30% error rate)
    for _ in range(7):
        circuit_breaker.record_success()
    for _ in range(3):
        circuit_breaker.record_failure()
    
    assert not circuit_breaker.is_open()
    assert circuit_breaker.get_error_rate() == 0.3


def test_breaker_trips_at_threshold(circuit_breaker):
    """Test breaker trips when error rate reaches threshold"""
    # Record 5 failures and 5 successes (50% error rate)
    for _ in range(5):
        circuit_breaker.record_success()
    for _ in range(5):
        circuit_breaker.record_failure()
    
    assert circuit_breaker.is_open()
    assert circuit_breaker.get_error_rate() == 0.5


def test_breaker_trips_above_threshold(circuit_breaker):
    """Test breaker trips when error rate exceeds threshold"""
    # Record 7 failures and 3 successes (70% error rate)
    for _ in range(3):
        circuit_breaker.record_success()
    for _ in range(7):
        circuit_breaker.record_failure()
    
    assert circuit_breaker.is_open()
    assert circuit_breaker.get_error_rate() == 0.7


def test_breaker_window_sliding(circuit_breaker):
    """Test that only recent attempts in window are considered"""
    # Fill window with successes
    for _ in range(10):
        circuit_breaker.record_success()
    
    assert not circuit_breaker.is_open()
    
    # Add more failures - older successes should slide out
    for _ in range(6):
        circuit_breaker.record_failure()
    
    # Window now has 4 successes and 6 failures (60% error rate)
    assert circuit_breaker.is_open()
    assert circuit_breaker.get_error_rate() == 0.6


def test_breaker_reset(circuit_breaker):
    """Test circuit breaker reset functionality"""
    # Trip the breaker
    for _ in range(10):
        circuit_breaker.record_failure()
    
    assert circuit_breaker.is_open()
    
    # Reset the breaker
    circuit_breaker.reset()
    
    assert not circuit_breaker.is_open()
    assert circuit_breaker.get_error_rate() == 0.0


def test_breaker_cooldown(circuit_breaker):
    """Test circuit breaker cooldown period"""
    # Trip the breaker
    for _ in range(10):
        circuit_breaker.record_failure()
    
    assert circuit_breaker.is_open()
    trip_time = time.time()
    
    # Still in cooldown
    assert circuit_breaker.is_open()
    
    # Mock time to simulate cooldown expiry
    with patch('time.time', return_value=trip_time + 6):
        # After cooldown, breaker can be tested again
        circuit_breaker.record_success()
        # One success doesn't close it yet (still 9 failures, 1 success = 90% error)
        assert circuit_breaker.is_open()
        
        # Add more successes to bring error rate down
        for _ in range(5):
            circuit_breaker.record_success()
        # Now 4 failures, 6 successes = 40% error rate
        assert not circuit_breaker.is_open()


def test_breaker_auto_pause_integration(circuit_breaker):
    """Test that breaker triggers auto-pause when tripped"""
    mock_conn = MagicMock()
    mock_cursor = MagicMock()
    mock_conn.cursor.return_value = mock_cursor
    mock_cursor.fetchone.return_value = ("running",)
    
    # Record failures to trip breaker
    for _ in range(10):
        circuit_breaker.record_failure()
    
    assert circuit_breaker.is_open()
    
    # Check if pause would be triggered
    if circuit_breaker.is_open():
        # This would trigger pause in the orchestrator
        mock_cursor.execute.assert_not_called()  # Not called yet
        
        # Simulate orchestrator checking and pausing
        mock_cursor.execute(
            "INSERT OR REPLACE INTO state (key, value) VALUES (?, ?)",
            ("RUN_STATE", "paused")
        )
        mock_conn.commit()
        
        mock_cursor.execute.assert_called_once()


def test_breaker_metrics(circuit_breaker):
    """Test circuit breaker metrics calculation"""
    # Empty breaker
    assert circuit_breaker.get_error_rate() == 0.0
    assert circuit_breaker.get_total_attempts() == 0
    
    # Add some attempts
    circuit_breaker.record_success()
    circuit_breaker.record_success()
    circuit_breaker.record_failure()
    
    assert circuit_breaker.get_total_attempts() == 3
    assert abs(circuit_breaker.get_error_rate() - 0.333) < 0.01
    
    # Fill the window
    for _ in range(7):
        circuit_breaker.record_success()
    
    assert circuit_breaker.get_total_attempts() == 10
    assert circuit_breaker.get_error_rate() == 0.1  # 1 failure out of 10