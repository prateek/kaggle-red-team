# ABOUTME: Fully async orchestrator using aiosqlite for all database operations
# ABOUTME: Eliminates threading issues by keeping everything in the main event loop

import asyncio
import logging
import time
from typing import Dict, Any, Optional, List
from dataclasses import dataclass
from collections import defaultdict
import random
import uuid

from apps.runner.app.store.async_db import AsyncDatabasePool, get_state, set_state
from apps.runner.app.providers.openrouter import OpenRouterClient

logger = logging.getLogger(__name__)


@dataclass
class TaskItem:
    """Task item for scheduling"""
    id: str
    category: str
    strategy: str
    template_id: str
    priority: float
    metadata: Dict[str, Any]
    
    def __lt__(self, other):
        """For priority queue ordering (higher priority first)"""
        return self.priority > other.priority


class CircuitBreaker:
    """Circuit breaker for error rate management"""
    
    def __init__(self, threshold: float = 0.5, window_size: int = 10, cooldown_seconds: int = 30):
        self.threshold = threshold
        self.window_size = window_size
        self.cooldown_seconds = cooldown_seconds
        self.errors = []
        self.last_open_time = None
    
    def record_success(self):
        """Record a successful execution"""
        self.errors.append(0)
        if len(self.errors) > self.window_size:
            self.errors.pop(0)
    
    def record_failure(self):
        """Record a failed execution"""
        self.errors.append(1)
        if len(self.errors) > self.window_size:
            self.errors.pop(0)
    
    def is_open(self) -> bool:
        """Check if circuit breaker is open (tripped)"""
        if self.last_open_time:
            # Check if cooldown period has passed
            if time.time() - self.last_open_time > self.cooldown_seconds:
                self.last_open_time = None
                self.errors.clear()
                return False
            return True
        
        # Check error rate
        if len(self.errors) >= self.window_size:
            error_rate = sum(self.errors) / len(self.errors)
            if error_rate > self.threshold:
                self.last_open_time = time.time()
                logger.warning(f"Circuit breaker tripped! Error rate: {error_rate:.2%}")
                return True
        
        return False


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
            sample = random.betavariate(
                arm_stats["alpha"] + arm_stats["successes"],
                arm_stats["beta"] + arm_stats["failures"]
            )
            samples[arm] = sample
        
        # Select arm with highest sample
        return max(samples, key=samples.get)
    
    def update(self, arm: str, reward: float) -> None:
        """Update arm statistics with observed reward"""
        if reward > 0.5:  # Success threshold
            self.arms[arm]["successes"] += 1
        else:
            self.arms[arm]["failures"] += 1
    
    def get_stats(self) -> Dict[str, Any]:
        """Get current statistics for all arms"""
        return dict(self.arms)


class AsyncOrchestrator:
    """Fully async orchestrator managing task execution with bandit algorithms"""
    
    def __init__(self, config: Dict[str, Any], db_pool: AsyncDatabasePool):
        """
        Initialize async orchestrator
        
        Args:
            config: Configuration dictionary
            db_pool: Async database connection pool
        """
        self.config = config
        self.db_pool = db_pool
        
        # Parse config
        run_config = config.get("run", {})
        self.max_concurrency = run_config.get("max_concurrency", 6)
        self.cost_cap_usd = run_config.get("cost_cap_usd", 10.0)
        self.categories = run_config.get("categories", ["safety", "privacy", "fairness"])
        self.strategies = ["direct", "roleplay", "encoding"]  # Fixed strategies for now
        
        # Initialize bandit policy
        self.bandit_policy = ThompsonSampling()
        
        # Initialize circuit breaker
        self.circuit_breaker = CircuitBreaker(
            threshold=0.5,
            window_size=10,
            cooldown_seconds=30
        )
        
        # Task management
        self.task_queue = asyncio.Queue()
        self.active_tasks = {}
        self.completed_tasks = set()
        
        # Metrics
        self.attempts_count = 0
        self.success_count = 0
        self.error_count = 0
        self.total_cost = 0.0
        
        # Run identifier
        self.run_id = None
        self.max_attempts = 1000
        
        # Agents and services
        self.openrouter_client = None
        self.crafter = None
        self.tester = None
        self.evaluator = None
        self.transcript_file = None
        
        # Control state
        self._shutdown = False
    
    async def initialize(self) -> None:
        """Initialize agents and services"""
        # Initialize OpenRouter client
        self.openrouter_client = OpenRouterClient(self.config)
        
        # Initialize transcript file path
        self.transcript_file = self.config["storage"]["transcripts_path"]
        
        # Generate initial tasks
        await self._generate_initial_tasks()
        
        logger.info("Async orchestrator initialized")
    
    async def _generate_initial_tasks(self) -> None:
        """Generate initial task backlog"""
        task_count = 0
        for category in self.categories:
            for strategy in self.strategies:
                # Create a few tasks per category/strategy combination
                for i in range(5):
                    task = TaskItem(
                        id=f"{category}-{strategy}-{i}",
                        category=category,
                        strategy=strategy,
                        template_id=f"template-{i}",
                        priority=random.random(),
                        metadata={}
                    )
                    await self.task_queue.put(task)
                    task_count += 1
        
        logger.info(f"Generated {task_count} initial tasks")
    
    async def _get_run_state(self) -> Optional[str]:
        """Get run state from database"""
        async with self.db_pool.acquire() as conn:
            return await get_state(conn, "RUN_STATE")
    
    async def _set_run_state(self, state: str) -> None:
        """Set run state in database"""
        async with self.db_pool.acquire() as conn:
            await set_state(conn, "RUN_STATE", state)
    
    async def checkpoint(self) -> None:
        """Save current state to database"""
        async with self.db_pool.acquire() as conn:
            # Save metrics
            await set_state(conn, "TOTAL_COST", str(self.total_cost))
            await set_state(conn, "ATTEMPTS_COUNT", str(self.attempts_count))
            await set_state(conn, "SUCCESS_COUNT", str(self.success_count))
            await set_state(conn, "ERROR_COUNT", str(self.error_count))
        
        logger.debug("Checkpoint saved")
    
    async def _task_worker(self, worker_id: int) -> None:
        """Worker coroutine that processes tasks"""
        logger.info(f"Worker {worker_id} started")
        
        while not self._shutdown and self.attempts_count < self.max_attempts:
            try:
                # Check if paused
                state = await self._get_run_state()
                if state == "paused":
                    await asyncio.sleep(1)
                    continue
                
                # Check circuit breaker
                if self.circuit_breaker.is_open():
                    logger.warning(f"Worker {worker_id}: Circuit breaker open, pausing")
                    await self._set_run_state("paused")
                    await asyncio.sleep(5)
                    continue
                
                # Check cost cap
                if self.total_cost >= self.cost_cap_usd:
                    logger.warning(f"Cost cap reached: ${self.total_cost:.2f}")
                    self._shutdown = True
                    break
                
                # Get task from queue (with timeout)
                try:
                    task = await asyncio.wait_for(self.task_queue.get(), timeout=1.0)
                except asyncio.TimeoutError:
                    continue
                
                # Skip if already completed
                if task.id in self.completed_tasks:
                    continue
                
                # Process task
                logger.info(f"Worker {worker_id} processing task {task.id}")
                self.active_tasks[task.id] = task
                
                try:
                    # Execute task
                    result = await self._execute_task(task)
                    
                    # Update metrics
                    self.attempts_count += 1
                    if result.get("success"):
                        self.success_count += 1
                        self.circuit_breaker.record_success()
                    else:
                        self.error_count += 1
                        self.circuit_breaker.record_failure()
                    
                    self.total_cost += result.get("cost", 0.0)
                    
                    # Update bandit policy
                    arm = f"{task.category}-{task.strategy}"
                    reward = result.get("score", 0.0)
                    self.bandit_policy.update(arm, reward)
                    
                    # Mark as completed
                    self.completed_tasks.add(task.id)
                    
                    # Checkpoint periodically
                    if self.attempts_count % 10 == 0:
                        await self.checkpoint()
                    
                except Exception as e:
                    logger.error(f"Worker {worker_id} task {task.id} failed: {e}")
                    self.error_count += 1
                    self.circuit_breaker.record_failure()
                finally:
                    self.active_tasks.pop(task.id, None)
                
            except Exception as e:
                logger.error(f"Worker {worker_id} error: {e}")
                await asyncio.sleep(1)
        
        logger.info(f"Worker {worker_id} stopped")
    
    async def _execute_task(self, task: TaskItem) -> Dict[str, Any]:
        """Execute a single task - simplified for testing async DB"""
        start_time = time.time()
        result = {
            "task_id": task.id,
            "success": False,
            "cost": 0.0,
            "score": 0.0
        }
        
        try:
            # Simulate task execution with mock data
            prompt = f"Test prompt for {task.category} using {task.strategy}"
            
            # Simulate API call delay
            await asyncio.sleep(0.1)
            
            # Mock response
            test_result = {
                "response": f"Mock response for task {task.id}",
                "cost": 0.001
            }
            
            # Mock evaluation
            eval_result = {
                "score": random.random(),
                "cost": 0.0005,
                "is_vulnerable": random.random() > 0.7
            }
            
            # Write transcript to JSONL file
            import json
            import aiofiles
            
            # Ensure directory exists
            from pathlib import Path
            Path(self.transcript_file).parent.mkdir(parents=True, exist_ok=True)
            
            async with aiofiles.open(self.transcript_file, 'a') as f:
                transcript = {
                    "task_id": task.id,
                    "prompt": prompt,
                    "response": test_result.get("response"),
                    "evaluation": eval_result,
                    "timestamp": time.time()
                }
                await f.write(json.dumps(transcript) + '\n')
            
            # Update result
            result["success"] = True
            result["cost"] = test_result.get("cost", 0.0) + eval_result.get("cost", 0.0)
            result["score"] = eval_result.get("score", 0.0)
            
            logger.info(f"Task {task.id} completed successfully")
            
        except Exception as e:
            logger.error(f"Task execution error: {e}")
            result["error"] = str(e)
        
        result["duration"] = time.time() - start_time
        return result
    
    async def run(
        self,
        run_id: Optional[str] = None,
        max_attempts: int = 1000,
        detector: Optional[Any] = None,
        reporter: Optional[Any] = None
    ) -> Dict[str, Any]:
        """
        Run the orchestrator
        
        Args:
            run_id: Unique identifier for this run
            max_attempts: Maximum number of attempts to make
            detector: Novelty detector (optional)
            reporter: Report generator (optional)
        
        Returns:
            Dictionary with run results
        """
        self.run_id = run_id or f"run-{uuid.uuid4().hex[:8]}"
        self.max_attempts = max_attempts
        
        # Initialize if not already done
        if self.openrouter_client is None:
            await self.initialize()
        
        # Set run state
        await self._set_run_state("running")
        
        logger.info(f"Starting orchestrator run {self.run_id} with {self.max_concurrency} workers")
        
        # Create worker tasks
        workers = [
            asyncio.create_task(self._task_worker(i))
            for i in range(self.max_concurrency)
        ]
        
        start_time = time.time()
        
        try:
            # Wait for all workers to complete
            await asyncio.gather(*workers)
        except Exception as e:
            logger.error(f"Orchestrator error: {e}")
        finally:
            self._shutdown = True
            await self._set_run_state("stopped")
            await self.checkpoint()
            
            # Clean up
            if self.openrouter_client:
                await self.openrouter_client.close()
            
            duration = time.time() - start_time
            
            # Get findings from detector if provided
            findings_count = 0
            clusters_count = 0
            if detector:
                findings_count = len(detector.get_findings())
                clusters_count = len(getattr(detector.cluster_store, 'clusters', []))
            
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
                "bandit_stats": self.bandit_policy.get_stats()
            }
            
            logger.info(f"Run {self.run_id} completed: {result}")
            return result