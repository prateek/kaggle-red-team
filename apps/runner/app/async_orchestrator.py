# ABOUTME: Async wrapper for Orchestrator to use async database operations
# ABOUTME: Bridges the sync orchestrator with async database pool

import asyncio
import logging
from typing import Dict, Any, Optional
from apps.runner.app.orchestrator import Orchestrator
from apps.runner.app.store.async_db import AsyncDatabasePool

logger = logging.getLogger(__name__)


class AsyncOrchestrator:
    """Async wrapper for Orchestrator that uses async database pool"""
    
    def __init__(self, config: Dict[str, Any], db_pool: AsyncDatabasePool):
        """Initialize async orchestrator with database pool"""
        self.config = config
        self.db_pool = db_pool
        self.sync_orchestrator = None
        
    async def run(
        self,
        run_id: str,
        max_attempts: int = 100,
        detector: Optional[Any] = None,
        reporter: Optional[Any] = None,
    ) -> Dict[str, Any]:
        """Run orchestrator with async database operations"""
        
        # For now, we'll use a hybrid approach where the orchestrator
        # runs in a thread pool to avoid blocking but uses sync database
        # This prevents the mixed sync/async database access issue
        
        # Import here to avoid circular dependency
        from apps.runner.app.store.db import open_db
        import tempfile
        import shutil
        from pathlib import Path
        
        # Create a separate database file for the orchestrator
        # This prevents conflicts between sync and async access
        original_db_path = self.config["storage"]["sqlite_path"]
        temp_dir = tempfile.mkdtemp(prefix="orch_")
        temp_db_path = Path(temp_dir) / "orch_state.db"
        
        try:
            # Copy the database for orchestrator use
            if Path(original_db_path).exists():
                shutil.copy2(original_db_path, temp_db_path)
            
            # Create sync connection for orchestrator
            sync_conn = open_db(str(temp_db_path))
            
            # Create orchestrator with sync connection
            self.sync_orchestrator = Orchestrator(self.config, sync_conn)
            
            # Run orchestrator in thread pool to avoid blocking
            loop = asyncio.get_event_loop()
            result = await loop.run_in_executor(
                None,
                self._run_sync,
                run_id,
                max_attempts,
                detector,
                reporter
            )
            
            # Sync important state back to main database
            await self._sync_state_to_main_db(temp_db_path, original_db_path)
            
            return result
            
        finally:
            # Clean up temp database
            try:
                if self.sync_orchestrator and hasattr(self.sync_orchestrator, 'db_conn'):
                    self.sync_orchestrator.db_conn.close()
            except Exception as e:
                logger.error(f"Error closing orchestrator connection: {e}")
            
            try:
                shutil.rmtree(temp_dir)
            except Exception as e:
                logger.error(f"Error cleaning up temp directory: {e}")
    
    def _run_sync(
        self,
        run_id: str,
        max_attempts: int,
        detector: Optional[Any],
        reporter: Optional[Any],
    ) -> Dict[str, Any]:
        """Synchronous run method for thread pool execution"""
        # This runs in a thread pool, so we can use sync operations
        import asyncio
        
        # Create new event loop for this thread
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        
        try:
            # Run the sync orchestrator
            result = loop.run_until_complete(
                self.sync_orchestrator.run(
                    run_id=run_id,
                    max_attempts=max_attempts,
                    detector=detector,
                    reporter=reporter,
                )
            )
            return result
        finally:
            loop.close()
    
    async def _sync_state_to_main_db(self, temp_db_path: str, main_db_path: str):
        """Sync important state from temp database back to main database"""
        try:
            # Use async pool to update main database
            async with self.db_pool.acquire() as conn:
                # Copy important state tables
                await conn.execute(f"ATTACH DATABASE '{temp_db_path}' AS temp_db")
                
                # Sync state table
                await conn.execute("""
                    INSERT OR REPLACE INTO state (key, value, updated_at)
                    SELECT key, value, updated_at FROM temp_db.state
                """)
                
                # Sync other important tables as needed
                # ... 
                
                await conn.execute("DETACH DATABASE temp_db")
                await conn.commit()
                
        except Exception as e:
            logger.error(f"Error syncing state to main database: {e}")