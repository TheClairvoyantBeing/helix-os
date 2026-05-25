"""
performance.py
---------------
Performance profiling and monitoring utilities for KERNEL.

Provides decorators for timing, memory profiling, and performance tracking.

Usage:
    from performance import time_it, memory_profile
    
    @time_it()
    def my_function():
        ...
    
    @memory_profile()
    def data_heavy_function():
        ...
"""

import time
import functools
import psutil
import os
from typing import Callable, Any, Dict
from pathlib import Path

from logger import get_logger

log = get_logger(__name__)


# ─── Performance metrics tracking ─────────────────────────────────────────────

class PerformanceMetrics:
    """Track and aggregate performance metrics."""
    
    def __init__(self):
        self.metrics: Dict[str, list] = {}
    
    def record(self, name: str, duration: float, memory_mb: float = 0):
        """Record a metric."""
        if name not in self.metrics:
            self.metrics[name] = []
        self.metrics[name].append({
            "duration": duration,
            "memory_mb": memory_mb,
            "timestamp": time.time()
        })
    
    def stats(self, name: str) -> Dict[str, float]:
        """Get stats for a metric."""
        if name not in self.metrics:
            return {}
        
        data = self.metrics[name]
        durations = [m["duration"] for m in data]
        
        return {
            "count": len(data),
            "total": sum(durations),
            "avg": sum(durations) / len(durations) if durations else 0,
            "min": min(durations) if durations else 0,
            "max": max(durations) if durations else 0,
        }
    
    def report(self) -> str:
        """Generate a performance report."""
        lines = ["", "╔═ PERFORMANCE REPORT ═╗", ""]
        for name in sorted(self.metrics.keys()):
            stats = self.stats(name)
            lines.append(f"  {name}:")
            lines.append(f"    Calls:  {stats.get('count', 0)}")
            lines.append(f"    Total:  {stats.get('total', 0):.2f}s")
            lines.append(f"    Avg:    {stats.get('avg', 0):.4f}s")
            lines.append(f"    Min:    {stats.get('min', 0):.4f}s")
            lines.append(f"    Max:    {stats.get('max', 0):.4f}s")
            lines.append("")
        
        return "\n".join(lines)


# Global metrics tracker
_metrics = PerformanceMetrics()


def get_metrics() -> PerformanceMetrics:
    """Get global metrics instance."""
    return _metrics


# ─── Decorators ───────────────────────────────────────────────────────────────

def time_it(name: str = None, threshold: float = 1.0):
    """
    Decorator to time function execution.
    
    Args:
        name: Metric name (defaults to function name)
        threshold: Log warning if exceeds threshold (seconds)
    
    Example:
        @time_it(threshold=5.0)
        def slow_function():
            ...
    """
    def decorator(func: Callable) -> Callable:
        metric_name = name or func.__name__
        
        @functools.wraps(func)
        def wrapper(*args, **kwargs) -> Any:
            start = time.perf_counter()
            try:
                result = func(*args, **kwargs)
                return result
            finally:
                duration = time.perf_counter() - start
                _metrics.record(metric_name, duration)
                
                if duration > threshold:
                    log.warning(
                        f"Slow execution: {metric_name} took {duration:.2f}s",
                        extra={"function": func.__name__, "duration": duration}
                    )
                else:
                    log.debug(
                        f"Execution: {metric_name} took {duration:.4f}s",
                        extra={"function": func.__name__, "duration": duration}
                    )
        
        return wrapper
    return decorator


def memory_profile(name: str = None, threshold_mb: float = 100):
    """
    Decorator to profile memory usage.
    
    Args:
        name: Metric name
        threshold_mb: Warn if memory usage exceeds threshold (MB)
    
    Example:
        @memory_profile(threshold_mb=500)
        def memory_heavy_function():
            ...
    """
    def decorator(func: Callable) -> Callable:
        metric_name = name or func.__name__
        
        @functools.wraps(func)
        def wrapper(*args, **kwargs) -> Any:
            process = psutil.Process(os.getpid())
            mem_before = process.memory_info().rss / 1024 / 1024  # MB
            
            start = time.perf_counter()
            try:
                result = func(*args, **kwargs)
                return result
            finally:
                mem_after = process.memory_info().rss / 1024 / 1024  # MB
                duration = time.perf_counter() - start
                mem_used = mem_after - mem_before
                
                _metrics.record(metric_name, duration, mem_used)
                
                if mem_used > threshold_mb:
                    log.warning(
                        f"High memory: {metric_name} used {mem_used:.1f}MB",
                        extra={"function": func.__name__, "memory_mb": mem_used}
                    )
                else:
                    log.debug(
                        f"Memory: {metric_name} used {mem_used:.1f}MB",
                        extra={"function": func.__name__, "memory_mb": mem_used}
                    )
        
        return wrapper
    return decorator


# ─── System monitoring ────────────────────────────────────────────────────────

def get_system_stats() -> Dict[str, Any]:
    """Get current system resource stats."""
    process = psutil.Process(os.getpid())
    
    return {
        "memory_mb": process.memory_info().rss / 1024 / 1024,
        "cpu_percent": process.cpu_percent(interval=0.1),
        "open_files": len(process.open_files()),
        "threads": process.num_threads(),
    }


def print_system_stats():
    """Print current system stats."""
    stats = get_system_stats()
    print("\n╔═ SYSTEM STATS ═╗")
    for key, value in stats.items():
        if isinstance(value, float):
            print(f"  {key:<20} : {value:>10.2f}")
        else:
            print(f"  {key:<20} : {value:>10}")
    print()


# ─── Profiling context manager ────────────────────────────────────────────────

class ProfileSection:
    """Context manager for profiling a code section."""
    
    def __init__(self, name: str, threshold: float = 1.0):
        self.name = name
        self.threshold = threshold
        self.start_time = None
    
    def __enter__(self):
        self.start_time = time.perf_counter()
        return self
    
    def __exit__(self, exc_type, exc_val, exc_tb):
        duration = time.perf_counter() - self.start_time
        _metrics.record(self.name, duration)
        
        if duration > self.threshold:
            log.warning(
                f"Slow section: {self.name} took {duration:.2f}s",
                extra={"duration": duration}
            )
        else:
            log.debug(
                f"Section: {self.name} took {duration:.4f}s",
                extra={"duration": duration}
            )


if __name__ == "__main__":
    # Example usage
    from logger import setup_global_logger
    
    setup_global_logger("DEBUG", "text")
    
    @time_it(threshold=0.1)
    def slow_function():
        time.sleep(0.2)
        return "done"
    
    @memory_profile(threshold_mb=10)
    def memory_heavy():
        data = [0] * 1000000
        return len(data)
    
    print("Testing time profiling...")
    slow_function()
    
    print("Testing memory profiling...")
    memory_heavy()
    
    print("Testing section profiling...")
    with ProfileSection("test_section", threshold=0.1):
        time.sleep(0.15)
    
    print(_metrics.report())
    print_system_stats()
