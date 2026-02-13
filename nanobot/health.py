"""Health check endpoints and utilities."""

import asyncio
import logging
import time
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Awaitable, Callable, Optional, Protocol

# Set up logging
logger = logging.getLogger(__name__)


class HealthStatus:
    """Health status constants."""

    HEALTHY = "healthy"
    UNHEALTHY = "unhealthy"
    UNKNOWN = "unknown"
    DEGRADED = "degraded"


@dataclass
class HealthCheckResult:
    """Result of a health check."""

    name: str
    status: str
    message: str
    response_time_ms: float
    timestamp: datetime = field(default_factory=datetime.utcnow)
    details: dict[str, Any] = field(default_factory=dict)

    @property
    def is_healthy(self) -> bool:
        """Check if the health check passed."""
        return self.status == HealthStatus.HEALTHY

    def to_dict(self) -> dict[str, Any]:
        """Convert to dictionary."""
        return {
            "name": self.name,
            "status": self.status,
            "message": self.message,
            "response_time_ms": round(self.response_time_ms, 2),
            "timestamp": self.timestamp.isoformat(),
            "details": self.details,
        }


class HealthCheckable(Protocol):
    """Protocol for components that can be health-checked."""

    async def health_check(self) -> dict[str, Any]:
        """Return health status as a dictionary."""
        ...


HealthCheckFunction = Callable[[], Awaitable[HealthCheckResult]]


class HealthManager:
    """
    Manager for health checks and system status.
    
    This class manages health checks for various components and
    provides an aggregated health status for the application.
    
    Example:
        >>> health_manager = HealthManager()
        >>> health_manager.register("llm", llm_provider)
        >>> health_manager.register_custom("database", check_database)
        >>> 
        >>> status = await health_manager.check_all()
        >>> print(status.overall_status)
    """

    def __init__(
        self,
        check_interval: int = 30,
        timeout: int = 5,
    ) -> None:
        """
        Initialize the health manager.
        
        Args:
            check_interval: Interval between automatic checks in seconds.
            timeout: Timeout for individual health checks in seconds.
        """
        self._components: dict[str, HealthCheckable] = {}
        self._custom_checks: dict[str, HealthCheckFunction] = {}
        self._check_interval = check_interval
        self._timeout = timeout
        self._last_results: dict[str, HealthCheckResult] = {}
        self._running = False
        self._task: Optional[asyncio.Task] = None
        self._started_at = datetime.utcnow()

    @property
    def uptime_seconds(self) -> float:
        """Get the uptime in seconds."""
        return (datetime.utcnow() - self._started_at).total_seconds()

    def register(
        self,
        name: str,
        component: HealthCheckable,
    ) -> None:
        """
        Register a component that implements the HealthCheckable protocol.
        
        Args:
            name: Unique name for the component.
            component: Component to health check.
        """
        self._components[name] = component
        logger.debug(f"Registered health check for component: {name}")

    def register_custom(
        self,
        name: str,
        check_func: HealthCheckFunction,
    ) -> None:
        """
        Register a custom health check function.
        
        Args:
            name: Unique name for the check.
            check_func: Async function that returns a HealthCheckResult.
        """
        self._custom_checks[name] = check_func
        logger.debug(f"Registered custom health check: {name}")

    def unregister(self, name: str) -> None:
        """
        Unregister a component or custom check.
        
        Args:
            name: Name of the component or check to remove.
        """
        self._components.pop(name, None)
        self._custom_checks.pop(name, None)
        self._last_results.pop(name, None)
        logger.debug(f"Unregistered health check: {name}")

    async def check_component(
        self,
        name: str,
        component: HealthCheckable,
    ) -> HealthCheckResult:
        """
        Run a health check on a single component.
        
        Args:
            name: Name of the component.
            component: Component to check.
        
        Returns:
            HealthCheckResult: The result of the health check.
        """
        start_time = time.monotonic()
        
        try:
            # Run the health check with timeout
            health_data = await asyncio.wait_for(
                component.health_check(),
                timeout=self._timeout,
            )
            
            response_time = (time.monotonic() - start_time) * 1000
            
            status = health_data.get("status", HealthStatus.UNKNOWN)
            message = health_data.get("message", "No message provided")
            details = health_data.get("details", {})
            
            return HealthCheckResult(
                name=name,
                status=status,
                message=message,
                response_time_ms=response_time,
                details=details,
            )
            
        except asyncio.TimeoutError:
            response_time = (time.monotonic() - start_time) * 1000
            return HealthCheckResult(
                name=name,
                status=HealthStatus.UNHEALTHY,
                message=f"Health check timed out after {self._timeout}s",
                response_time_ms=response_time,
                details={"timeout": self._timeout},
            )
            
        except Exception as e:
            response_time = (time.monotonic() - start_time) * 1000
            logger.error(f"Health check failed for {name}: {e}")
            return HealthCheckResult(
                name=name,
                status=HealthStatus.UNHEALTHY,
                message=f"Health check failed: {str(e)}",
                response_time_ms=response_time,
                details={"error": str(e), "error_type": type(e).__name__},
            )

    async def check_custom(
        self,
        name: str,
        check_func: HealthCheckFunction,
    ) -> HealthCheckResult:
        """
        Run a custom health check function.
        
        Args:
            name: Name of the check.
            check_func: The check function to run.
        
        Returns:
            HealthCheckResult: The result of the health check.
        """
        try:
            return await asyncio.wait_for(
                check_func(),
                timeout=self._timeout,
            )
        except asyncio.TimeoutError:
            return HealthCheckResult(
                name=name,
                status=HealthStatus.UNHEALTHY,
                message=f"Health check timed out after {self._timeout}s",
                response_time_ms=self._timeout * 1000,
                details={"timeout": self._timeout},
            )
        except Exception as e:
            logger.error(f"Custom health check failed for {name}: {e}")
            return HealthCheckResult(
                name=name,
                status=HealthStatus.UNHEALTHY,
                message=f"Health check failed: {str(e)}",
                response_time_ms=0.0,
                details={"error": str(e), "error_type": type(e).__name__},
            )

    async def check_all(self) -> "SystemHealth":
        """
        Run all registered health checks.
        
        Returns:
            SystemHealth: Aggregated health status of all components.
        """
        results: dict[str, HealthCheckResult] = {}
        
        # Check all registered components
        component_checks = [
            self.check_component(name, component)
            for name, component in self._components.items()
        ]
        
        # Check all custom checks
        custom_checks = [
            self.check_custom(name, check_func)
            for name, check_func in self._custom_checks.items()
        ]
        
        # Run all checks concurrently
        all_checks = component_checks + custom_checks
        if all_checks:
            check_results = await asyncio.gather(*all_checks, return_exceptions=True)
            
            for result in check_results:
                if isinstance(result, Exception):
                    logger.error(f"Health check raised exception: {result}")
                else:
                    results[result.name] = result
        
        self._last_results = results
        return SystemHealth(
            results=results,
            uptime_seconds=self.uptime_seconds,
        )

    async def start_monitoring(self) -> None:
        """
        Start automatic health check monitoring.
        
        This runs health checks in the background at the configured interval.
        """
        if self._running:
            return
        
        self._running = True
        self._task = asyncio.create_task(self._monitoring_loop())
        logger.info("Started health monitoring")

    async def stop_monitoring(self) -> None:
        """Stop automatic health check monitoring."""
        if not self._running:
            return
        
        self._running = False
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
        logger.info("Stopped health monitoring")

    async def _monitoring_loop(self) -> None:
        """Background loop for periodic health checks."""
        while self._running:
            try:
                await self.check_all()
            except Exception as e:
                logger.error(f"Error during health monitoring: {e}")
            
            try:
                await asyncio.sleep(self._check_interval)
            except asyncio.CancelledError:
                break

    def get_last_results(self) -> dict[str, HealthCheckResult]:
        """Get the most recent health check results."""
        return self._last_results.copy()

    def __repr__(self) -> str:
        """Get string representation."""
        return (
            f"HealthManager("
            f"components={len(self._components)}, "
            f"custom_checks={len(self._custom_checks)}, "
            f"running={self._running}"
            f")"
        )


@dataclass
class SystemHealth:
    """Aggregated health status of the entire system."""

    results: dict[str, HealthCheckResult]
    uptime_seconds: float

    @property
    def overall_status(self) -> str:
        """Get the overall health status."""
        if not self.results:
            return HealthStatus.UNKNOWN
        
        statuses = [r.status for r in self.results.values()]
        
        if all(s == HealthStatus.HEALTHY for s in statuses):
            return HealthStatus.HEALTHY
        elif any(s == HealthStatus.UNHEALTHY for s in statuses):
            return HealthStatus.UNHEALTHY
        else:
            return HealthStatus.DEGRADED

    @property
    def is_healthy(self) -> bool:
        """Check if the system is fully healthy."""
        return self.overall_status == HealthStatus.HEALTHY

    @property
    def healthy_count(self) -> int:
        """Count of healthy components."""
        return sum(1 for r in self.results.values() if r.is_healthy)

    @property
    def total_count(self) -> int:
        """Total number of checked components."""
        return len(self.results)

    def to_dict(self) -> dict[str, Any]:
        """Convert to dictionary representation."""
        return {
            "status": self.overall_status,
            "uptime_seconds": round(self.uptime_seconds, 2),
            "checks": {
                name: result.to_dict()
                for name, result in self.results.items()
            },
            "summary": {
                "healthy": self.healthy_count,
                "total": self.total_count,
            },
        }


# Singleton health manager instance
_health_manager: Optional[HealthManager] = None


def get_health_manager() -> HealthManager:
    """
    Get or create the singleton health manager instance.
    
    Returns:
        HealthManager: The global health manager instance.
    """
    global _health_manager
    if _health_manager is None:
        _health_manager = HealthManager()
    return _health_manager


def reset_health_manager() -> None:
    """Reset the singleton health manager instance."""
    global _health_manager
    _health_manager = None


# Common health check functions
async def check_memory_usage(
    threshold_percent: float = 90.0,
) -> HealthCheckResult:
    """
    Check system memory usage.
    
    Args:
        threshold_percent: Memory usage threshold for unhealthy status.
    
    Returns:
        HealthCheckResult: Memory health status.
    """
    try:
        import psutil
        
        memory = psutil.virtual_memory()
        used_percent = memory.percent
        
        status = (
            HealthStatus.HEALTHY
            if used_percent < threshold_percent
            else HealthStatus.UNHEALTHY
        )
        
        return HealthCheckResult(
            name="memory",
            status=status,
            message=f"Memory usage: {used_percent:.1f}%",
            response_time_ms=0.0,
            details={
                "total_gb": round(memory.total / (1024**3), 2),
                "available_gb": round(memory.available / (1024**3), 2),
                "used_percent": used_percent,
                "threshold_percent": threshold_percent,
            },
        )
    except ImportError:
        return HealthCheckResult(
            name="memory",
            status=HealthStatus.UNKNOWN,
            message="psutil not installed, cannot check memory",
            response_time_ms=0.0,
        )


async def check_disk_usage(
    path: str = "/",
    threshold_percent: float = 90.0,
) -> HealthCheckResult:
    """
    Check disk usage.
    
    Args:
        path: Path to check.
        threshold_percent: Disk usage threshold for unhealthy status.
    
    Returns:
        HealthCheckResult: Disk health status.
    """
    try:
        import psutil
        
        disk = psutil.disk_usage(path)
        used_percent = (disk.used / disk.total) * 100
        
        status = (
            HealthStatus.HEALTHY
            if used_percent < threshold_percent
            else HealthStatus.UNHEALTHY
        )
        
        return HealthCheckResult(
            name="disk",
            status=status,
            message=f"Disk usage: {used_percent:.1f}%",
            response_time_ms=0.0,
            details={
                "total_gb": round(disk.total / (1024**3), 2),
                "free_gb": round(disk.free / (1024**3), 2),
                "used_percent": used_percent,
                "threshold_percent": threshold_percent,
            },
        )
    except ImportError:
        return HealthCheckResult(
            name="disk",
            status=HealthStatus.UNKNOWN,
            message="psutil not installed, cannot check disk",
            response_time_ms=0.0,
        )
