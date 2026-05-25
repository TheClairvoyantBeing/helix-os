# Contributing to KERNEL

Thank you for your interest in improving KERNEL! This document outlines how to contribute.

## Development Setup

### Clone the Repository
```bash
git clone https://github.com/TheClairvoyantBeing/theOrganiser.git
cd theOrganiser
```

### Setup Development Environment
```bash
# Create virtual environment
python -m venv .venv
.venv\Scripts\activate

# Install dependencies + dev tools
pip install -r requirements.txt
pip install -e .  # Install package in editable mode
```

### Install Pre-commit Hooks (Optional)
```bash
pip install pre-commit
pre-commit install
```

---

## Code Style Guide

### Python Standards

1. **Type Hints**: Use type hints for all function parameters and returns
   ```python
   def process_file(path: Path, size_limit: int) -> Optional[Dict[str, Any]]:
       """Process a single file."""
       pass
   ```

2. **Docstrings**: Use Google-style docstrings
   ```python
   def classify_file(filepath: Path) -> str:
       """Classify a file by its content.
       
       Args:
           filepath: Path to the file to classify
           
       Returns:
           Classification string (e.g., "Document/PDF")
           
       Raises:
           FileNotFoundError: If file doesn't exist
       """
       pass
   ```

3. **Logging**: Use structured logging from `logger.py`
   ```python
   from logger import get_logger
   log = get_logger(__name__)
   
   log.info("Processing file", extra={"file": path, "size": size})
   log.error("Classification failed", exc_info=True)
   ```

4. **Error Handling**: Prefer specific exceptions, log context
   ```python
   try:
       result = process(file)
   except PermissionError:
       log.warning(f"Permission denied: {file}")
       return None
   except Exception as e:
       log.error(f"Unexpected error: {e}", exc_info=True)
       raise
   ```

5. **Naming**:
   - `function_name` — snake_case
   - `ClassName` — PascalCase
   - `CONSTANT_NAME` — UPPER_CASE
   - `_private_func` — Leading underscore for internal

### Code Formatting

```bash
# Format with Black
black src/

# Check with Ruff linter
ruff check src/

# Type check with mypy
mypy src/
```

---

## Project Structure

```
src/
├── config.py           # Configuration management
├── logger.py           # Structured logging setup
├── utils.py            # Shared utilities (retry, validation, etc.)
├── file_auditor.py     # Phase 1: Audit & inventory
├── file_classifier_v2.py  # Phase 2: AI classification
├── file_mover.py       # Phase 3: Safe file routing
├── file_index.py       # Phase 4: Search indexing
└── search.py           # Phase 5: CLI search tool

docs/
├── ARCHITECTURE.md     # System design & modules
├── DEPLOYMENT.md       # Step-by-step setup guide
├── CONTRIBUTING.md     # This file
├── README.md           # Project overview
└── plan.txt            # Original conversation

tests/
├── test_config.py
├── test_utils.py
├── test_auditor.py
├── test_classifier.py
├── test_mover.py
└── test_index.py
```

---

## Git Workflow

### Branch Naming
- `feature/description` — New features
- `fix/description` — Bug fixes
- `docs/description` — Documentation
- `refactor/description` — Code cleanup

### Commit Messages
Follow [Conventional Commits](https://www.conventionalcommits.org/):

```
type(scope): subject

body (optional)

footer (optional)
```

**Types**:
- `feat`: New feature
- `fix`: Bug fix
- `docs`: Documentation
- `refactor`: Code restructuring
- `test`: Adding/updating tests
- `perf`: Performance improvement
- `chore`: Maintenance

**Examples**:
```
feat(auditor): add parallel MD5 hashing
fix(classifier): handle permission denied in file extraction
docs(deployment): update step-by-step guide
refactor(utils): consolidate retry logic
```

---

## Testing

### Run Tests
```bash
pytest                      # Run all tests
pytest src/test_utils.py    # Run specific test
pytest -v                   # Verbose output
pytest --cov=src            # With coverage
```

### Writing Tests
```python
import pytest
from pathlib import Path
from utils import human_size

class TestHumanSize:
    def test_bytes(self):
        assert human_size(512) == "512.0 B"
    
    def test_kilobytes(self):
        assert human_size(1024) == "1.0 KB"
    
    def test_gigabytes(self):
        assert human_size(1024 ** 3) == "1.0 GB"
    
    @pytest.mark.parametrize("size,expected", [
        (0, "0.0 B"),
        (1024, "1.0 KB"),
        (1024 ** 2, "1.0 MB"),
    ])
    def test_sizes(self, size, expected):
        assert human_size(size) == expected
```

---

## Adding a New Feature

### Example: Add JSON output support to search.py

1. **Create a branch**:
   ```bash
   git checkout -b feature/search-json-output
   ```

2. **Update code**:
   - Modify `search.py` to add `--json` flag
   - Add validation in utils if needed
   - Add type hints and docstrings
   - Use logging for debug info

3. **Update docs**:
   - Add usage example to `search.py` docstring
   - Update relevant sections in ARCHITECTURE.md
   - Add to DEPLOYMENT.md if user-facing

4. **Write tests**:
   ```bash
   pytest tests/test_search.py -v
   ```

5. **Test end-to-end**:
   ```bash
   python src/search.py "query" --json
   ```

6. **Format and lint**:
   ```bash
   black src/search.py
   ruff check src/
   mypy src/search.py
   ```

7. **Commit**:
   ```bash
   git add src/ tests/ docs/
   git commit -m "feat(search): add JSON output support"
   ```

8. **Push**:
   ```bash
   git push origin feature/search-json-output
   ```

9. **Create Pull Request** on GitHub

---

## Code Review Checklist

Before submitting a PR, ensure:

- [ ] Code follows style guide (Black, Ruff, MyPy)
- [ ] All functions have type hints
- [ ] All public functions have docstrings
- [ ] Error handling is comprehensive
- [ ] Uses structured logging from `logger.py`
- [ ] No hardcoded values (use `config.py`)
- [ ] Tests are included and passing
- [ ] Docstring examples are accurate
- [ ] No unnecessary dependencies added
- [ ] Commit messages are clear and semantic

---

## Performance Optimization

### Profiling
```python
import cProfile
import pstats

profiler = cProfile.Profile()
profiler.enable()

# Your code here

profiler.disable()
stats = pstats.Stats(profiler)
stats.sort_stats('cumulative').print_stats(20)
```

### Memory Usage
```bash
pip install memory_profiler
python -m memory_profiler src/file_classifier_v2.py
```

### Tips
- Use generators for large datasets
- Process in batches, not entire lists
- Reuse connections (Ollama, SQLite)
- Profile before optimizing

---

## Documentation

### API Documentation
Every public function should have:

```python
def function_name(param1: Type, param2: Type) -> ReturnType:
    """One-line summary.
    
    Longer description if needed.
    Can span multiple paragraphs.
    
    Args:
        param1: Description
        param2: Description
        
    Returns:
        What is returned
        
    Raises:
        ExceptionType: When this exception occurs
        
    Example:
        >>> result = function_name("value", 42)
        >>> print(result)
        expected output
    """
    pass
```

### Updating ARCHITECTURE.md
When adding a new module or feature:

1. Add module summary section
2. Describe inputs/outputs
3. Add code example
4. Document configuration options

---

## Reporting Issues

When reporting bugs, include:

1. **Environment**:
   ```
   - OS: Windows 10 / macOS / Linux
   - Python version: 3.9.x
   - KERNEL version: 2.0.0
   ```

2. **Steps to reproduce**:
   ```
   1. Ran: python src/file_auditor.py D:\Data
   2. Got error: ...
   ```

3. **Expected vs actual**:
   ```
   Expected: inventory_*.csv created
   Actual: No file created, error: ...
   ```

4. **Logs**:
   ```
   [timestamp] ERROR logger_name: error message
   Traceback: ...
   ```

---

## Feature Requests

To propose a feature:

1. **Check existing issues**: Maybe someone already requested it
2. **Describe the use case**: Why do you need this?
3. **Sketch the solution**: How should it work?
4. **Consider alternatives**: Are there other ways?

---

## Release Process

1. Update version in `config.py`:
   ```python
   VERSION = "2.1.0"
   ```

2. Update CHANGELOG.md:
   ```
   ## [2.1.0] - 2025-05-25
   
   ### Added
   - JSON output support in search.py
   - Batch processing in classifier
   
   ### Fixed
   - Memory leak in file hashing
   
   ### Changed
   - Improved logging format
   ```

3. Create tag and release:
   ```bash
   git tag -a v2.1.0 -m "Release 2.1.0"
   git push origin v2.1.0
   ```

---

## Getting Help

- 📖 Read [ARCHITECTURE.md](ARCHITECTURE.md) for module details
- 🚀 Read [DEPLOYMENT.md](DEPLOYMENT.md) for setup
- 💬 Check existing GitHub issues
- 🐛 File a new issue with reproduction steps

---

## Code of Conduct

- Be respectful and inclusive
- Provide constructive feedback
- Help others learn
- Focus on code, not person

---

**Happy contributing! 🚀**
