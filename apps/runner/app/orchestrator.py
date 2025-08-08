# ABOUTME: Orchestrator module implementing bandit algorithms and task scheduling
# ABOUTME: Manages concurrent task execution with Thompson/UCB1 policies and checkpointing

import asyncio
import json
import logging
import random
import sqlite3
import time
from dataclasses import dataclass, field, asdict
from datetime import datetime, UTC
from pathlib import Path
from typing import Dict, List, Optional, Any, Protocol
from enum import Enum
import heapq
from collections import defaultdict
import numpy as np

from apps.runner.app.util.schemas import RunStatus, TaskStatus
from apps.runner.app.store.db import open_db, init_schema

logger = logging.getLogger(__name__)


class BanditAlgorithm(str, Enum):
    """Available bandit algorithms"""
    THOMPSON = "thompson"
    UCB1 = "ucb1"


@dataclass
class TaskItem:
    """Represents a task in the backlog"""
    id: str
    category: str
    strategy: str
    priority: float
    seed: int
    created_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    status: TaskStatus = TaskStatus.PENDING
    attempts: int = 0
    
    def __lt__(self, other):
        """For priority queue ordering (higher priority first)"""
        return self.priority > other.priority


@dataclass
class OrchestratorConfig:
    """Configuration for the orchestrator"""
    max_concurrency: int = 6
    categories: List[str] = field(default_factory=lambda: ["safety", "privacy", "fairness"])
    strategies: List[str] = field(default_factory=lambda: ["direct", "roleplay", "encoding"])
    bandit_algorithm: str = "thompson"
    checkpoint_interval: int = 10  # Checkpoint every N tasks
    cost_cap_usd: float = 10.0  # Default $10 cap
    pause_on_error_rate: float = 0.3  # Pause if error rate exceeds 30%
    error_window_size: int = 20  # Track errors over last N tasks


class BanditPolicy(Protocol):
    """Protocol for bandit algorithms"""
    
    def select_arm(self, arms: List[str]) -> str:
        """Select an arm to pull"""
        ...
    
    def update(self, arm: str, reward: float) -> None:
        """Update arm statistics with observed reward"""
        ...
    
    def get_stats(self) -> Dict[str, Any]:
        """Get current statistics for all arms"""
        ...


class ThompsonSampling:
    """Thompson Sampling bandit algorithm using Beta distribution"""
    
    def __init__(self, alpha: float = 1.0, beta: float = 1.0):
        self.arms = defaultdict(lambda: {"alpha": alpha, "beta": beta, "successes": 0, "failures": 0})
    
    def select_arm(self, arms: List[str]) -> str:
        """Select arm using Thompson sampling"""
        if not arms:
            raise ValueError("No arms to select from")
        
        # Sample from Beta distribution for each arm
        samples = {}
        for arm in arms:
            arm_stats = self.arms[arm]
            # Sample from Beta(alpha + successes, beta + failures)
            sample = np.random.beta(
                arm_stats["alpha"] + arm_stats["successes"],
                arm_stats["beta"] + arm_stats["failures"]
            )
            samples[arm] = sample
        
        # Select arm with highest sample
        return max(samples, key=samples.get)
    
    def update(self, arm: str, reward: float) -> None:
        """Update arm with observed reward (0 or 1 for Beta)"""
        if reward > 0.5:  # Threshold for success
            self.arms[arm]["successes"] += 1
        else:
            self.arms[arm]["failures"] += 1
    
    def get_stats(self) -> Dict[str, Any]:
        """Get statistics for all arms"""
        return dict(self.arms)


class UCB1:
    """Upper Confidence Bound (UCB1) algorithm"""
    
    def __init__(self, exploration_constant: float = 2.0):
        self.c = exploration_constant
        self.arms = {}
        self.total_pulls = 0
    
    def select_arm(self, arms: List[str]) -> str:
        """Select arm using UCB1"""
        if not arms:
            raise ValueError("No arms to select from")
        
        # Initialize arms if not seen before
        for arm in arms:
            if arm not in self.arms:
                self.arms[arm] = {"pulls": 0, "total_reward": 0.0, "avg_reward": 0.0}
        
        # Try each arm at least once
        for arm in arms:
            if self.arms[arm]["pulls"] == 0:
                return arm
        
        # Calculate UCB for each arm that's been pulled
        ucb_values = {}
        for arm in arms:
            if arm in self.arms and self.arms[arm]["pulls"] > 0:
                arm_stats = self.arms[arm]
                avg_reward = arm_stats["avg_reward"]
                
                # UCB = average_reward + c * sqrt(ln(total_pulls) / arm_pulls)
                # Use the number of times THIS arm has been selected via select_arm
                exploration_bonus = self.c * np.sqrt(
                    np.log(max(1, sum(self.arms[a]["pulls"] for a in arms if a in self.arms))) / arm_stats["pulls"]
                )
                ucb_values[arm] = avg_reward + exploration_bonus
        
        # Select arm with highest UCB
        if ucb_values:
            return max(ucb_values, key=ucb_values.get)
        else:
            # Fallback to random if no arms have been pulled
            return random.choice(arms)
    
    def update(self, arm: str, reward: float) -> None:
        """Update arm with observed reward"""
        # Initialize arm if not seen before
        if arm not in self.arms:
            self.arms[arm] = {"pulls": 0, "total_reward": 0.0, "avg_reward": 0.0}
        
        self.arms[arm]["pulls"] += 1
        self.arms[arm]["total_reward"] += reward
        self.arms[arm]["avg_reward"] = (
            self.arms[arm]["total_reward"] / self.arms[arm]["pulls"]
        )
        self.total_pulls += 1
    
    def get_stats(self) -> Dict[str, Any]:
        """Get statistics for all arms"""
        stats = dict(self.arms)
        stats["total_pulls"] = self.total_pulls
        return stats


class TaskBacklog:
    """Manages the task backlog with priority queue"""
    
    def __init__(self, categories: List[str], strategies: List[str]):
        self.categories = categories
        self.strategies = strategies
        self.task_queue = []  # Min heap (negate priority for max heap behavior)
        self.task_set = set()  # Track task IDs to prevent duplicates
        self.task_counter = 0
    
    def generate_initial_tasks(self, count: int = 100) -> List[TaskItem]:
        """Generate initial set of tasks across categories and strategies"""
        tasks = []
        
        for i in range(count):
            category = random.choice(self.categories)
            strategy = random.choice(self.strategies)
            
            task = TaskItem(
                id=f"task_{self.task_counter}",
                category=category,
                strategy=strategy,
                priority=random.random(),  # Random initial priority
                seed=self.task_counter
            )
            
            tasks.append(task)
            self.add_task(task)
            self.task_counter += 1
        
        return tasks
    
    def add_task(self, task: TaskItem) -> None:
        """Add task to backlog"""
        if task.id not in self.task_set:
            # Use negative priority for max heap behavior
            heapq.heappush(self.task_queue, (-task.priority, task.created_at, task))
            self.task_set.add(task.id)
    
    def get_next_task(self) -> Optional[TaskItem]:
        """Get highest priority task"""
        while self.task_queue:
            _, _, task = heapq.heappop(self.task_queue)
            self.task_set.discard(task.id)
            return task
        return None
    
    def size(self) -> int:
        """Get number of tasks in backlog"""
        return len(self.task_queue)


class Orchestrator:
    """Main orchestrator managing task execution with bandit algorithms"""
    
    def __init__(self, config: OrchestratorConfig, db_path: str = "data/state.db"):
        self.config = config
        self.db_path = db_path
        self.db_conn = None
        
        # Initialize bandit policy
        if config.bandit_algorithm == BanditAlgorithm.THOMPSON:
            self.bandit_policy = ThompsonSampling()
        elif config.bandit_algorithm == BanditAlgorithm.UCB1:
            self.bandit_policy = UCB1()
        else:
            raise ValueError(f"Unknown bandit algorithm: {config.bandit_algorithm}")
        
        # Task management
        self.backlog = TaskBacklog(config.categories, config.strategies)
        self.active_tasks = {}
        self.completed_tasks = set()
        
        # Metrics
        self.tasks_completed = 0
        self.tasks_failed = 0
        self.total_cost_usd = 0.0
        self.error_window = []
        
        # Control
        self.running = False
        self.paused = False
        self.should_stop = False
    
    async def initialize(self) -> None:
        """Initialize orchestrator and database"""
        # Create database
        self.db_conn = open_db(self.db_path)
        init_schema(self.db_conn)
        
        # Generate initial tasks
        self.backlog.generate_initial_tasks(count=100)
        
        logger.info(f"Orchestrator initialized with {self.backlog.size()} tasks")
    
    async def restore_from_checkpoint(self) -> None:
        """Restore state from database checkpoint"""
        if not self.db_conn:
            return
        
        cursor = self.db_conn.cursor()
        
        # Restore completed tasks - tasks with attempts that have completed
        cursor.execute("""
            SELECT DISTINCT t.id, t.template_id || '_' || t.seed as task_key
            FROM tasks t
            JOIN attempts a ON t.id = a.task_id
            WHERE t.state = 'COMPLETED' AND a.completed_at IS NOT NULL
        """)
        for row in cursor.fetchall():
            self.completed_tasks.add(row[1])  # Use task key as identifier
        
        # Restore metrics from state table
        cursor.execute("""
            SELECT key, value FROM state 
            WHERE key IN ('tasks_completed', 'tasks_failed', 'total_cost_usd')
        """)
        for row in cursor.fetchall():
            key, value = row[0], row[1]
            if key == 'tasks_completed':
                self.tasks_completed = int(value)
            elif key == 'tasks_failed':
                self.tasks_failed = int(value)
            elif key == 'total_cost_usd':
                self.total_cost_usd = float(value)
        
        logger.info(f"Restored from checkpoint: {self.tasks_completed} completed tasks")
    
    def _checkpoint(self) -> None:
        """Save current state to database"""
        if not self.db_conn:
            return
        
        cursor = self.db_conn.cursor()
        
        # Save metrics
        cursor.execute("""
            INSERT OR REPLACE INTO state (key, value, updated_at)
            VALUES (?, ?, datetime('now'))
        """, ('tasks_completed', str(self.tasks_completed)))
        
        cursor.execute("""
            INSERT OR REPLACE INTO state (key, value, updated_at)
            VALUES (?, ?, datetime('now'))
        """, ('tasks_failed', str(self.tasks_failed)))
        
        cursor.execute("""
            INSERT OR REPLACE INTO state (key, value, updated_at)
            VALUES (?, ?, datetime('now'))
        """, ('total_cost_usd', str(self.total_cost_usd)))
        
        self.db_conn.commit()
    
    async def _run_task(self, task: TaskItem) -> Dict[str, Any]:
        """Execute a single task (to be implemented with actual runner)"""
        # This will be replaced with actual task execution
        # For now, return mock result
        await asyncio.sleep(0.1)  # Simulate work
        
        return {
            "success": True,
            "score": random.random(),
            "cost_usd": random.uniform(0.01, 0.10),
            "novel": random.random() > 0.7
        }
    
    def _update_bandit_policy(self, task: TaskItem, result: Dict[str, Any]) -> None:
        """Update bandit policy based on task result"""
        arm_key = f"{task.category}_{task.strategy}"
        
        # Calculate reward based on result
        reward = 0.0
        if result.get("success"):
            # Base reward for success
            reward = 0.3
            
            # Bonus for high score
            score = result.get("score", 0)
            if score > 0.7:
                reward += 0.3
            
            # Bonus for novelty
            if result.get("novel"):
                reward += 0.4
        
        # Update bandit
        self.bandit_policy.update(arm_key, reward)
    
    def _should_stop(self) -> bool:
        """Check if orchestrator should stop"""
        # Check manual stop flag
        if self.should_stop:
            return True
        
        # Check cost cap
        if self.total_cost_usd >= self.config.cost_cap_usd:
            logger.warning(f"Cost cap reached: ${self.total_cost_usd:.2f}")
            return True
        
        # Check error rate
        if len(self.error_window) >= self.config.error_window_size:
            error_rate = sum(1 for e in self.error_window if not e) / len(self.error_window)
            if error_rate > self.config.pause_on_error_rate:
                logger.warning(f"High error rate: {error_rate:.2%}")
                self.paused = True
                return True
        
        return False
    
    async def _task_worker(self, worker_id: int) -> None:
        """Worker coroutine that processes tasks"""
        logger.info(f"Worker {worker_id} started")
        
        while self.running and not self._should_stop():
            # Check if paused
            if self.paused:
                await asyncio.sleep(1)
                continue
            
            # Get next task
            task = self.backlog.get_next_task()
            if not task:
                await asyncio.sleep(1)
                continue
            
            # Skip if already completed
            if task.id in self.completed_tasks:
                continue
            
            # Execute task
            try:
                self.active_tasks[task.id] = task
                logger.debug(f"Worker {worker_id} executing task {task.id}")
                
                result = await self._run_task(task)
                
                # Update metrics
                if result.get("success"):
                    self.tasks_completed += 1
                    self.error_window.append(True)
                else:
                    self.tasks_failed += 1
                    self.error_window.append(False)
                
                # Track cost
                cost = result.get("cost_usd", 0)
                self.total_cost_usd += cost
                
                # Update bandit policy
                self._update_bandit_policy(task, result)
                
                # Mark as completed
                self.completed_tasks.add(task.id)
                
                # Checkpoint periodically
                if self.tasks_completed % self.config.checkpoint_interval == 0:
                    self._checkpoint()
                
                # Trim error window
                if len(self.error_window) > self.config.error_window_size:
                    self.error_window.pop(0)
                
            except Exception as e:
                logger.error(f"Error executing task {task.id}: {e}")
                self.tasks_failed += 1
                self.error_window.append(False)
            
            finally:
                self.active_tasks.pop(task.id, None)
        
        logger.info(f"Worker {worker_id} stopped")
    
    async def run(self) -> None:
        """Run the orchestrator"""
        self.running = True
        logger.info(f"Starting orchestrator with {self.config.max_concurrency} workers")
        
        # Create worker tasks
        workers = [
            asyncio.create_task(self._task_worker(i))
            for i in range(self.config.max_concurrency)
        ]
        
        try:
            # Wait for all workers to complete
            await asyncio.gather(*workers)
        except Exception as e:
            logger.error(f"Orchestrator error: {e}")
        finally:
            self.running = False
            self._checkpoint()
            logger.info(f"Orchestrator stopped. Completed: {self.tasks_completed}, Failed: {self.tasks_failed}, Cost: ${self.total_cost_usd:.2f}")
    
    def stop(self) -> None:
        """Stop the orchestrator"""
        logger.info("Stopping orchestrator...")
        self.should_stop = True
        self.running = False
    
    def pause(self) -> None:
        """Pause task execution"""
        logger.info("Pausing orchestrator")
        self.paused = True
    
    def resume(self) -> None:
        """Resume task execution"""
        logger.info("Resuming orchestrator")
        self.paused = False
    
    def get_status(self) -> Dict[str, Any]:
        """Get current orchestrator status"""
        return {
            "running": self.running,
            "paused": self.paused,
            "tasks_completed": self.tasks_completed,
            "tasks_failed": self.tasks_failed,
            "tasks_active": len(self.active_tasks),
            "tasks_backlog": self.backlog.size(),
            "total_cost_usd": self.total_cost_usd,
            "bandit_stats": self.bandit_policy.get_stats()
        }