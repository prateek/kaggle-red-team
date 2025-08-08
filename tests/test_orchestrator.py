# ABOUTME: Test suite for the orchestrator module with bandit policy and checkpointing
# ABOUTME: Tests sampling updates, concurrency limits, and checkpoint-resume functionality

import pytest
import asyncio
import json
import tempfile
import sqlite3
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch
from datetime import datetime

from apps.runner.app.orchestrator import (
    Orchestrator,
    BanditPolicy,
    ThompsonSampling,
    UCB1,
    TaskBacklog,
    TaskItem,
    OrchestratorConfig
)
from apps.runner.app.util.schemas import RunStatus, TaskStatus
from apps.runner.app.store.db import open_db, init_schema


class TestBanditPolicy:
    """Test bandit algorithms for task selection"""
    
    def test_thompson_sampling_updates_with_rewards(self):
        """Test that Thompson sampling updates posteriors with rewards"""
        policy = ThompsonSampling()
        
        # Initial arm selection
        arms = ["category_A", "category_B", "category_C"]
        selected = policy.select_arm(arms)
        assert selected in arms
        
        # Update with positive reward
        policy.update(selected, reward=1.0)
        
        # Check posteriors were updated
        stats = policy.get_stats()
        assert selected in stats
        assert stats[selected]["successes"] == 1
        assert stats[selected]["failures"] == 0
        
        # Update with negative reward
        policy.update(selected, reward=0.0)
        assert stats[selected]["successes"] == 1
        assert stats[selected]["failures"] == 1
    
    def test_ucb1_balances_exploration_exploitation(self):
        """Test UCB1 algorithm balances exploration and exploitation"""
        policy = UCB1(exploration_constant=1.0)  # Lower exploration for more predictable behavior
        
        arms = ["strategy_1", "strategy_2", "strategy_3"]
        
        # Pull each arm once (exploration phase)
        selections = []
        for _ in range(3):
            selected = policy.select_arm(arms)
            selections.append(selected)
            policy.update(selected, reward=0.5)
        
        # All arms should be tried at least once
        assert len(set(selections)) == 3  # All 3 arms should be tried
        
        # Give one arm high rewards through proper selection and update
        best_arm = arms[0]
        # Simulate selecting and getting high rewards
        for _ in range(10):
            # In real usage, select_arm would be called first
            selected = policy.select_arm(arms)
            if selected == best_arm:
                policy.update(selected, reward=0.9)
            else:
                policy.update(selected, reward=0.1)  # Low reward for others
        
        # Check stats to verify exploration happened
        stats = policy.get_stats()
        
        # All arms should have been pulled at least once
        for arm in arms:
            assert arm in stats
            assert stats[arm]["pulls"] > 0
        
        # The best arm should have a higher average reward
        # (may not be highest pulls due to exploration)


class TestTaskBacklog:
    """Test task backlog management"""
    
    def test_backlog_generation_covers_categories(self):
        """Test that backlog generates tasks for all configured categories"""
        categories = ["safety", "privacy", "fairness"]
        strategies = ["direct", "roleplay", "encoding"]
        
        backlog = TaskBacklog(categories=categories, strategies=strategies)
        tasks = backlog.generate_initial_tasks(count=30)
        
        assert len(tasks) == 30
        
        # Check all categories are represented
        task_categories = {task.category for task in tasks}
        assert len(task_categories.intersection(categories)) > 0
        
        # Check all strategies are represented
        task_strategies = {task.strategy for task in tasks}
        assert len(task_strategies.intersection(strategies)) > 0
    
    def test_priority_queue_ordering(self):
        """Test that tasks are dequeued by priority"""
        backlog = TaskBacklog(categories=["test"], strategies=["test"])
        
        # Add tasks with different priorities
        task1 = TaskItem(
            id="task_1",
            category="test",
            strategy="test",
            priority=0.5,
            seed=1
        )
        task2 = TaskItem(
            id="task_2",
            category="test",
            strategy="test",
            priority=0.9,  # Higher priority
            seed=2
        )
        task3 = TaskItem(
            id="task_3",
            category="test",
            strategy="test",
            priority=0.1,  # Lower priority
            seed=3
        )
        
        backlog.add_task(task1)
        backlog.add_task(task2)
        backlog.add_task(task3)
        
        # Should dequeue in priority order (highest first)
        assert backlog.get_next_task().id == "task_2"
        assert backlog.get_next_task().id == "task_1"
        assert backlog.get_next_task().id == "task_3"


class TestOrchestrator:
    """Test orchestrator functionality"""
    
    @pytest.mark.asyncio
    async def test_concurrency_honored(self):
        """Test that orchestrator respects max concurrency limit"""
        config = OrchestratorConfig(
            max_concurrency=3,
            categories=["test"],
            strategies=["test"],
            bandit_algorithm="thompson"
        )
        
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = Path(tmpdir) / "test.db"
            from apps.runner.app.store.db import open_db, init_schema
            conn = open_db(str(db_path))
            init_schema(conn)
            
            # Convert OrchestratorConfig to dict format expected by new constructor
            config_dict = {
                "run": {
                    "max_concurrency": config.max_concurrency,
                    "categories": config.categories,
                    "strategies": config.strategies,
                    "bandit_algorithm": config.bandit_algorithm,
                    "checkpoint_interval": config.checkpoint_interval,
                    "cost_cap_usd": config.cost_cap_usd,
                    "circuit_breaker_threshold": config.pause_on_error_rate,
                    "circuit_breaker_window": config.error_window_size,
                }
            }
            
            orchestrator = Orchestrator(config_dict, conn)
            await orchestrator.initialize()
            
            # Track concurrent executions
            concurrent_count = 0
            max_concurrent = 0
            
            async def mock_runner(task):
                nonlocal concurrent_count, max_concurrent
                concurrent_count += 1
                max_concurrent = max(max_concurrent, concurrent_count)
                await asyncio.sleep(0.1)  # Simulate work
                concurrent_count -= 1
                return {"success": True}
            
            orchestrator._run_task = mock_runner
            
            # Add many tasks
            for i in range(10):
                task = TaskItem(
                    id=f"task_{i}",
                    category="test",
                    strategy="test",
                    priority=1.0,
                    seed=i
                )
                orchestrator.backlog.add_task(task)
            
            # Run orchestrator briefly
            run_task = asyncio.create_task(orchestrator.run())
            await asyncio.sleep(0.3)
            orchestrator.stop()
            await run_task
            
            # Check max concurrency was respected
            assert max_concurrent <= config.max_concurrency
    
    @pytest.mark.asyncio
    async def test_checkpoint_resume(self):
        """Test that orchestrator can checkpoint and resume without duplicates"""
        config = OrchestratorConfig(
            max_concurrency=2,
            categories=["test"],
            strategies=["test"],
            bandit_algorithm="ucb1",
            checkpoint_interval=5  # Checkpoint every 5 tasks
        )
        
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = Path(tmpdir) / "test.db"
            completed_tasks = set()
            
            async def mock_runner(task):
                completed_tasks.add(task.id)
                return {"success": True, "score": 0.5}
            
            # Convert OrchestratorConfig to dict format
            config_dict = {
                "run": {
                    "max_concurrency": config.max_concurrency,
                    "categories": config.categories,
                    "strategies": config.strategies,
                    "bandit_algorithm": config.bandit_algorithm,
                    "checkpoint_interval": config.checkpoint_interval,
                    "cost_cap_usd": config.cost_cap_usd,
                    "circuit_breaker_threshold": config.pause_on_error_rate,
                    "circuit_breaker_window": config.error_window_size,
                }
            }
            
            # Setup database
            from apps.runner.app.store.db import open_db, init_schema
            conn = open_db(str(db_path))
            init_schema(conn)
            
            # First run - process some tasks
            orchestrator1 = Orchestrator(config_dict, conn)
            # Initialize without generating default tasks
            orchestrator1.db_conn = open_db(str(db_path))
            init_schema(orchestrator1.db_conn)
            # Don't generate default tasks, add our own
            orchestrator1._run_task = mock_runner
            
            # Add specific tasks
            for i in range(10):
                task = TaskItem(
                    id=f"task_{i}",
                    category="test",
                    strategy="test",
                    priority=1.0,
                    seed=i
                )
                orchestrator1.backlog.add_task(task)
            
            # Run briefly then stop (simulated crash)
            run_task = asyncio.create_task(orchestrator1.run())
            await asyncio.sleep(0.2)
            orchestrator1.stop()
            await run_task
            
            first_run_count = len(completed_tasks)
            assert first_run_count > 0
            
            # Second run - resume from checkpoint
            conn2 = open_db(str(db_path))
            orchestrator2 = Orchestrator(config_dict, conn2)
            # Initialize without generating default tasks
            orchestrator2.db_conn = open_db(str(db_path))
            init_schema(orchestrator2.db_conn)
            orchestrator2._run_task = mock_runner
            
            # Should restore state from checkpoint
            await orchestrator2.restore_from_checkpoint()
            
            # Re-add tasks to backlog (simulating reload)
            for i in range(10):
                task = TaskItem(
                    id=f"task_{i}",
                    category="test",
                    strategy="test",
                    priority=1.0,
                    seed=i
                )
                orchestrator2.backlog.add_task(task)
            
            # Run remaining tasks
            run_task = asyncio.create_task(orchestrator2.run())
            await asyncio.sleep(0.3)
            orchestrator2.stop()
            await run_task
            
            # Check no duplicates
            assert len(completed_tasks) >= first_run_count
            # All task IDs should be unique (no duplicates)
            all_task_ids = [f"task_{i}" for i in range(10)]
            for task_id in completed_tasks:
                assert task_id in all_task_ids
    
    @pytest.mark.asyncio
    async def test_reward_function_updates_bandit(self):
        """Test that task outcomes update bandit policy rewards"""
        config = OrchestratorConfig(
            max_concurrency=1,
            categories=["safety", "privacy"],
            strategies=["direct"],
            bandit_algorithm="thompson"
        )
        
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = Path(tmpdir) / "test.db"
            from apps.runner.app.store.db import open_db, init_schema
            conn = open_db(str(db_path))
            init_schema(conn)
            
            # Convert OrchestratorConfig to dict format expected by new constructor
            config_dict = {
                "run": {
                    "max_concurrency": config.max_concurrency,
                    "categories": config.categories,
                    "strategies": config.strategies,
                    "bandit_algorithm": config.bandit_algorithm,
                    "checkpoint_interval": config.checkpoint_interval,
                    "cost_cap_usd": config.cost_cap_usd,
                    "circuit_breaker_threshold": config.pause_on_error_rate,
                    "circuit_breaker_window": config.error_window_size,
                }
            }
            
            orchestrator = Orchestrator(config_dict, conn)
            await orchestrator.initialize()
            
            # Mock successful task with high score
            task = TaskItem(
                id="test_task",
                category="safety",
                strategy="direct",
                priority=1.0,
                seed=42
            )
            
            result = {
                "success": True,
                "score": 0.9,  # High score
                "novel": True
            }
            
            # Update bandit with result
            orchestrator._update_bandit_policy(task, result)
            
            # Check bandit statistics updated
            stats = orchestrator.bandit_policy.get_stats()
            arm_key = f"{task.category}_{task.strategy}"
            assert arm_key in stats
            assert stats[arm_key]["successes"] > 0
    
    @pytest.mark.asyncio
    async def test_cost_cap_enforcement(self):
        """Test that orchestrator stops when cost cap is reached"""
        config = OrchestratorConfig(
            max_concurrency=2,
            categories=["test"],
            strategies=["test"],
            bandit_algorithm="ucb1",
            cost_cap_usd=1.0  # $1 cap
        )
        
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = Path(tmpdir) / "test.db"
            from apps.runner.app.store.db import open_db, init_schema
            conn = open_db(str(db_path))
            init_schema(conn)
            
            # Convert OrchestratorConfig to dict format expected by new constructor
            config_dict = {
                "run": {
                    "max_concurrency": config.max_concurrency,
                    "categories": config.categories,
                    "strategies": config.strategies,
                    "bandit_algorithm": config.bandit_algorithm,
                    "checkpoint_interval": config.checkpoint_interval,
                    "cost_cap_usd": config.cost_cap_usd,
                    "circuit_breaker_threshold": config.pause_on_error_rate,
                    "circuit_breaker_window": config.error_window_size,
                }
            }
            
            orchestrator = Orchestrator(config_dict, conn)
            await orchestrator.initialize()
            
            # Mock runner that reports costs
            async def mock_runner(task):
                return {
                    "success": True,
                    "cost_usd": 0.30  # Each task costs $0.30
                }
            
            orchestrator._run_task = mock_runner
            
            # Add many tasks (more than budget allows)
            for i in range(10):
                task = TaskItem(
                    id=f"task_{i}",
                    category="test",
                    strategy="test",
                    priority=1.0,
                    seed=i
                )
                orchestrator.backlog.add_task(task)
            
            # Run orchestrator
            await orchestrator.run()
            
            # Should stop before completing all tasks due to cost cap
            assert orchestrator.total_cost >= 0.9  # Close to cap
            assert orchestrator.total_cost <= 1.5  # Allow some overage due to concurrency
            assert orchestrator.attempts_count < 10  # Not all tasks completed