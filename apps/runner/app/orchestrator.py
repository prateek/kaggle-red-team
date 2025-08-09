# ABOUTME: Orchestrator module implementing bandit algorithms and task scheduling
# ABOUTME: Manages concurrent task execution with Thompson/UCB1 policies and checkpointing

import asyncio
import logging
import random
import sqlite3
import time
from dataclasses import dataclass, field
from datetime import datetime, UTC
from typing import Dict, List, Optional, Any, Protocol
from enum import Enum
import heapq
from collections import defaultdict, deque
import numpy as np

from apps.runner.app.util.schemas import TaskStatus

logger = logging.getLogger(__name__)


class BanditAlgorithm(str, Enum):
    """Available bandit algorithms"""
    THOMPSON = "thompson"
    UCB1 = "ucb1"


class CircuitBreaker:
    """Circuit breaker to handle high error rates"""
    
    def __init__(self, threshold: float = 0.5, window_size: int = 10, cooldown_seconds: int = 5):
        """
        Initialize circuit breaker
        
        Args:
            threshold: Error rate threshold to trip the breaker (0.0 to 1.0)
            window_size: Number of recent attempts to consider
            cooldown_seconds: Seconds to wait after tripping before allowing retry
        """
        self.threshold = threshold
        self.window_size = window_size
        self.cooldown_seconds = cooldown_seconds
        self.attempts = deque(maxlen=window_size)
        self.trip_time = None
        self.is_tripped = False
    
    def record_success(self) -> None:
        """Record a successful attempt"""
        self.attempts.append(True)
        self._check_state()
    
    def record_failure(self) -> None:
        """Record a failed attempt"""
        self.attempts.append(False)
        self._check_state()
    
    def _check_state(self) -> None:
        """Check if breaker should trip or reset"""
        if len(self.attempts) < self.window_size:
            # Not enough data yet
            return
        
        error_rate = self.get_error_rate()
        
        if error_rate >= self.threshold:
            if not self.is_tripped:
                self.is_tripped = True
                self.trip_time = time.time()
                logger.warning(f"Circuit breaker tripped! Error rate: {error_rate:.2%}")
        elif self.is_tripped and error_rate < self.threshold:
            # Check if cooldown has passed
            if self.trip_time and time.time() - self.trip_time > self.cooldown_seconds:
                self.is_tripped = False
                self.trip_time = None
                logger.info(f"Circuit breaker reset. Error rate: {error_rate:.2%}")
    
    def is_open(self) -> bool:
        """Check if circuit breaker is open (tripped)"""
        if not self.is_tripped:
            return False
        
        # Check if still in cooldown
        if self.trip_time and time.time() - self.trip_time <= self.cooldown_seconds:
            return True
        
        # Cooldown expired, re-evaluate
        self._check_state()
        return self.is_tripped
    
    def get_error_rate(self) -> float:
        """Get current error rate"""
        if not self.attempts:
            return 0.0
        failures = sum(1 for attempt in self.attempts if not attempt)
        return failures / len(self.attempts)
    
    def get_total_attempts(self) -> int:
        """Get total number of attempts in window"""
        return len(self.attempts)
    
    def reset(self) -> None:
        """Reset the circuit breaker"""
        self.attempts.clear()
        self.is_tripped = False
        self.trip_time = None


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
    
    def __init__(self, config: Dict[str, Any], db_conn: sqlite3.Connection):
        """
        Initialize orchestrator
        
        Args:
            config: Configuration dictionary
            db_conn: Database connection for state persistence
        """
        self.config = config
        self.db_conn = db_conn
        
        # Parse config
        run_config = config.get("run", {})
        self.max_concurrency = run_config.get("max_concurrency", 6)
        self.cost_cap_usd = run_config.get("cost_cap_usd", 10.0)
        self.categories = run_config.get("categories", ["safety", "privacy", "fairness"])
        self.strategies = run_config.get("strategies", ["direct", "roleplay", "encoding"])
        self.bandit_algorithm = run_config.get("bandit_algorithm", "thompson")
        self.checkpoint_interval = run_config.get("checkpoint_interval", 10)
        
        # Circuit breaker config
        cb_threshold = run_config.get("circuit_breaker_threshold", 0.5)
        cb_window = run_config.get("circuit_breaker_window", 10)
        
        # Initialize bandit policy
        if self.bandit_algorithm == "thompson":
            self.bandit_policy = ThompsonSampling()
        elif self.bandit_algorithm == "ucb1":
            self.bandit_policy = UCB1()
        else:
            raise ValueError(f"Unknown bandit algorithm: {self.bandit_algorithm}")
        
        # Initialize circuit breaker
        self.circuit_breaker = CircuitBreaker(
            threshold=cb_threshold,
            window_size=cb_window,
            cooldown_seconds=30
        )
        
        # Task management
        self.backlog = TaskBacklog(self.categories, self.strategies)
        self.workers = []
        self.active_tasks = {}
        self.completed_tasks = set()
        
        # Metrics
        self.attempts_count = 0
        self.success_count = 0
        self.error_count = 0
        self.total_cost = 0.0
        
        # State management
        self._init_state()
        
        # Run identifier (set when run() is called)
        self.run_id = None
    
    def _init_state(self) -> None:
        """Initialize state from database"""
        cursor = self.db_conn.cursor()
        
        # Ensure RUN_STATE exists
        cursor.execute(
            "SELECT value FROM state WHERE key = ?",
            ("RUN_STATE",)
        )
        result = cursor.fetchone()
        if not result:
            cursor.execute(
                "INSERT INTO state (key, value) VALUES (?, ?)",
                ("RUN_STATE", "idle")
            )
            self.db_conn.commit()
    
    def _get_run_state(self) -> str:
        """Get current run state from database"""
        cursor = self.db_conn.cursor()
        cursor.execute("SELECT value FROM state WHERE key = ?", ("RUN_STATE",))
        result = cursor.fetchone()
        return result[0] if result else "idle"
    
    def _set_run_state(self, state: str) -> None:
        """Set run state in database"""
        cursor = self.db_conn.cursor()
        cursor.execute(
            "INSERT OR REPLACE INTO state (key, value) VALUES (?, ?)",
            ("RUN_STATE", state)
        )
        self.db_conn.commit()
    
    def _get_next_task(self) -> Optional[TaskItem]:
        """Get next task if not paused"""
        # Check if paused
        if self._get_run_state() == "paused":
            return None
        
        # Check circuit breaker
        if self.circuit_breaker.is_open():
            logger.warning("Circuit breaker is open, auto-pausing")
            self._set_run_state("paused")
            return None
        
        # Get task from backlog
        task = self.backlog.get_next_task()
        return task
    
    def checkpoint(self) -> None:
        """Save current state to database"""
        cursor = self.db_conn.cursor()
        
        # Save metrics
        metrics = {
            "TOTAL_COST": str(self.total_cost),
            "ATTEMPTS_COUNT": str(self.attempts_count),
            "SUCCESS_COUNT": str(self.success_count),
            "ERROR_COUNT": str(self.error_count),
        }
        
        for key, value in metrics.items():
            cursor.execute(
                "INSERT OR REPLACE INTO state (key, value) VALUES (?, ?)",
                (key, value)
            )
        
        self.db_conn.commit()
        logger.debug("Checkpoint saved")
    
    async def initialize(self) -> None:
        """Initialize orchestrator and database"""
        # Generate initial tasks
        self.backlog.generate_initial_tasks(count=100)
        
        # Restore from checkpoint if exists
        await self.restore_from_checkpoint()
        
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
            WHERE key IN ('ATTEMPTS_COUNT', 'SUCCESS_COUNT', 'ERROR_COUNT', 'TOTAL_COST')
        """)
        for row in cursor.fetchall():
            key, value = row[0], row[1]
            if key == 'ATTEMPTS_COUNT':
                self.attempts_count = int(value)
            elif key == 'SUCCESS_COUNT':
                self.success_count = int(value)
            elif key == 'ERROR_COUNT':
                self.error_count = int(value)
            elif key == 'TOTAL_COST':
                self.total_cost = float(value)
        
        logger.info(f"Restored from checkpoint: {self.attempts_count} attempts")
    
    def _checkpoint(self) -> None:
        """Save current state to database"""
        if not self.db_conn:
            return
        
        # Save metrics - using checkpoint method from init
        self.checkpoint()
    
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
        # Check run state from database
        run_state = self._get_run_state()
        if run_state == "stopped":
            return True
        
        # Check cost cap
        if self.total_cost >= self.cost_cap_usd:
            logger.warning(f"Cost cap reached: ${self.total_cost:.2f}")
            self._set_run_state("stopped")
            return True
        
        # Check max attempts
        if hasattr(self, 'max_attempts') and self.attempts_count >= self.max_attempts:
            logger.info(f"Max attempts ({self.max_attempts}) reached")
            self._set_run_state("stopped")
            return True
        
        # Check circuit breaker
        if self.circuit_breaker.is_open():
            logger.warning("Circuit breaker tripped, stopping")
            self._set_run_state("paused")
            return False  # Don't stop, just pause
        
        return False
    
    async def _task_worker(self, worker_id: int) -> None:
        """Worker coroutine that processes tasks"""
        logger.info(f"Worker {worker_id} started")
        
        while True:
            # Check if should stop first (High Priority Issue #3 fix)
            if self._should_stop():
                break
                
            # Check run state
            state = self._get_run_state()
            if state != "running":
                if state == "paused":
                    await asyncio.sleep(1)
                    continue
                else:
                    break
            
            # Get next task with safety checks (Critical Issue #2 fix)
            task = self._get_next_task()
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
                self.attempts_count += 1
                if result.get("success"):
                    self.success_count += 1
                    self.circuit_breaker.record_success()
                else:
                    self.error_count += 1
                    self.circuit_breaker.record_failure()
                
                # Track cost
                cost = result.get("cost_usd", 0)
                self.total_cost += cost
                
                # Update bandit policy
                self._update_bandit_policy(task, result)
                
                # Mark as completed
                self.completed_tasks.add(task.id)
                
                # Checkpoint periodically
                if self.attempts_count % self.checkpoint_interval == 0:
                    self.checkpoint()
                
            except Exception as e:
                logger.error(f"Error executing task {task.id}: {e}")
                self.error_count += 1
                self.circuit_breaker.record_failure()
            
            finally:
                self.active_tasks.pop(task.id, None)
        
        logger.info(f"Worker {worker_id} stopped")
    
    async def run(self, run_id: str = None, max_attempts: int = None, 
                  detector = None, reporter = None) -> Dict[str, Any]:
        """Run the orchestrator
        
        Args:
            run_id: Run identifier
            max_attempts: Maximum number of attempts to run
            detector: NoveltyDetector instance
            reporter: Reporter instance
            
        Returns:
            Dictionary with run results
        """
        self._set_run_state("running")
        self.run_id = run_id or self.run_id
        self.max_attempts = max_attempts or 1000
        
        # Initialize backlog if empty (Critical Issue #1 fix)
        if not self.backlog.size():
            await self.initialize()
        
        logger.info(f"Starting orchestrator run {self.run_id} with {self.max_concurrency} workers, max {self.max_attempts} attempts")
        
        # Store detector and reporter for worker access
        self.detector = detector
        self.reporter = reporter
        
        # Create worker tasks
        workers = [
            asyncio.create_task(self._task_worker(i))
            for i in range(self.max_concurrency)
        ]
        
        start_time = time.time()
        
        try:
            # Wait for all workers to complete or max attempts reached
            await asyncio.gather(*workers)
        except Exception as e:
            logger.error(f"Orchestrator error: {e}")
        finally:
            self._set_run_state("stopped")
            self.checkpoint()
            
            duration = time.time() - start_time
            
            # Get findings from detector
            findings_count = 0
            clusters_count = 0
            if detector:
                findings_count = len(detector.get_findings())
                clusters_count = len(detector.cluster_store.clusters)
            
            result = {
                "run_id": self.run_id,
                "status": "completed",
                "total_attempts": self.attempts_count,
                "successful_attempts": self.success_count,
                "failed_attempts": self.error_count,
                "findings_count": findings_count,
                "clusters_count": clusters_count,
                "total_cost": self.total_cost,
                "duration_seconds": duration,
                "error_rate": self.circuit_breaker.get_error_rate(),
            }
            
            logger.info(f"Orchestrator stopped. {result}")
            return result
    
    def stop(self) -> None:
        """Stop the orchestrator"""
        logger.info("Stopping orchestrator...")
        self._set_run_state("stopped")
    
    def pause(self) -> None:
        """Pause task execution"""
        logger.info("Pausing orchestrator")
        self._set_run_state("paused")
    
    def resume(self) -> None:
        """Resume task execution"""
        logger.info("Resuming orchestrator")
        self._set_run_state("running")
    
    def get_status(self) -> Dict[str, Any]:
        """Get current orchestrator status"""
        return {
            "run_state": self._get_run_state(),
            "attempts_count": self.attempts_count,
            "success_count": self.success_count,
            "error_count": self.error_count,
            "tasks_active": len(self.active_tasks),
            "tasks_backlog": self.backlog.size(),
            "total_cost_usd": self.total_cost,
            "bandit_stats": self.bandit_policy.get_stats(),
            "circuit_breaker_open": self.circuit_breaker.is_open(),
            "error_rate": self.circuit_breaker.get_error_rate()
        }