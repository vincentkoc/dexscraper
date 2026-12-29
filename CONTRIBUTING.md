# Contributing to DexScraper

We welcome contributions! This guide will help you get started with developing and contributing to DexScraper.

## 🚀 Development Setup

### Prerequisites

- Python 3.11+
- Git

### Quick Start

1. **Fork and Clone**
   ```bash
   git clone https://github.com/YOUR_USERNAME/dexscraper.git
   cd dexscraper
   ```

2. **Install Development Dependencies**
   ```bash
   pip install -e .[dev]
   ```

3. **Install Pre-commit Hooks**
   ```bash
   pre-commit install
   ```

4. **Verify Installation**
   ```bash
   pytest tests/ -v
   ```

## 🧪 Testing

### Running Tests

```bash
# Run offline unit tests (default; live WebSocket tests are skipped)
pytest
# or: make test

# Run with coverage
pytest --cov=dexscraper --cov-report=html

# Run live network / WebSocket tests (hits DexScreener; may hang or fail offline)
DEXSCRAPER_LIVE=1 pytest -m integration
# or: make test-live

# Skip slow tests
pytest -m "not slow"

# Run specific test file
pytest tests/test_scraper.py -v
```

### Test Structure

- **Unit Tests**: Individual functions and classes
  - `tests/test_scraper.py`: Core scraper functionality
  - `tests/test_config.py`: Configuration validation
  - `tests/test_models.py`: Data model serialization
  - `tests/test_cli.py`: CLI interface testing

- **Integration Tests**: End-to-end scenarios
  - `tests/test_enhanced_ohlc.py`: OHLC data processing
  - `tests/test_edge_cases.py`: Protocol edge cases

- **Protocol Tests**: Binary data handling
  - `tests/test_decode_pair.py`: Pair decoding edge cases

## 🔧 Code Quality

### Formatting and Linting

```bash
# Format code
ruff format dexscraper/ tests/

# Lint code (includes import sorting)
ruff check dexscraper/ tests/

# Type check
mypy dexscraper/

# Run all pre-commit hooks
pre-commit run --all-files
```

### Code Style Guidelines

- **Ruff**: Formatting (88 char line length), linting and import sorting
- **mypy**: Type checking with strict settings
- **pytest**: Testing framework

### Pre-commit Hooks

We use pre-commit hooks to ensure code quality:

- Trailing whitespace removal
- End of file fixing
- YAML validation
- Large file checks
- Merge conflict detection
- Debug statement detection
- Ruff formatting and linting (incl. import sorting)
- mypy type checking
- bandit security scanning

## 🏗️ Architecture

### Package Structure

```
dexscraper/
├── __init__.py          # Package exports and version
├── scraper.py           # Main DexScraper class
├── extraction/          # Binary extraction heuristics mixed into DexScraper
│   ├── symbols.py       #   token symbol/name detection
│   ├── numeric.py       #   IEEE 754 / uint32 field decoding
│   ├── metadata.py      #   addresses, URLs, protocols, age markers
│   └── records.py       #   assembling TokenProfile records
├── config.py            # Configuration classes and enums
├── models.py            # Data models (TradingPair, TokenProfile, etc.)
├── protocol.py          # Binary protocol decoder (legacy)
├── enhanced_protocol.py # Enhanced protocol with OHLC support
├── cloudflare_bypass.py # Cloudflare bypass utilities
├── cli.py               # Rich-based CLI interface
├── utils.py             # Utility functions
└── _version.py          # Auto-generated version (setuptools-scm)
```

### Key Components

- **DexScraper**: Main class for WebSocket connections and data extraction
- **ScrapingConfig**: Configuration system with presets
- **Models**: Data structures for trading pairs, OHLC data, and token profiles
- **CLI**: Rich-based command-line interface
- **Protocol Decoders**: Binary protocol handlers for DexScreener's data format

## 🐛 Reporting Issues

### Bug Reports

Please include:

1. **Environment**: Python version, OS, package versions
2. **Steps to reproduce**: Clear, minimal reproduction case
3. **Expected behavior**: What should happen
4. **Actual behavior**: What actually happens
5. **Logs**: Any error messages or debug output

### Feature Requests

Please include:

1. **Use case**: Why is this feature needed?
2. **Proposed solution**: How should it work?
3. **Alternatives**: Other solutions you've considered

## 🎯 Development Workflow

### 1. Create Feature Branch

```bash
git checkout -b feature/your-feature-name
```

### 2. Make Changes

- Write code following our style guidelines
- Add tests for new functionality
- Update documentation as needed

### 3. Test Your Changes

```bash
# Run tests
pytest

# Check code quality
pre-commit run --all-files

# Manual testing
python -m dexscraper --help
```

### 4. Commit Changes

```bash
git add .
git commit -m "feat: add your feature description"
```

We use conventional commit messages:
- `feat:` - New features
- `fix:` - Bug fixes
- `docs:` - Documentation changes
- `test:` - Adding or updating tests
- `refactor:` - Code refactoring
- `chore:` - Maintenance tasks

### 5. Submit Pull Request

1. Push your branch to your fork
2. Create a pull request against the main branch
3. Fill out the pull request template
4. Wait for review and address feedback

## 🔒 Security

### Security Scanning

We use several security tools:

```bash
# Dependency vulnerability scanning
safety check

# Code security analysis
bandit -r dexscraper/

# Check for secrets in code
pre-commit run --all-files
```

### Reporting Security Issues

For security vulnerabilities, please email directly instead of creating a public issue.

## 📦 Release Process

### Version Management

- We use `setuptools-scm` for automatic version management
- Versions are derived from git tags
- Development versions include commit information

### Creating Releases

Merge the release notes and required checks to `main` first. Releases use an
annotated, signed `vX.Y.Z` tag on that reviewed commit; setuptools-scm derives
the package version directly from the tag.

```bash
git tag -s v2.0.0 <reviewed-main-commit> -m "Release v2.0.0"
git push origin refs/tags/v2.0.0
```

The tag push starts `.github/workflows/release.yml`. It verifies the immutable
annotated tag object, exact source commit and current `main` ancestry, then runs
the same offline CI gates (Python 3.11–3.14 tests with 65% coverage, Ruff,
mypy, security checks and distribution build). Wheel and source metadata must
match the package name, tag version and `Requires-Python`; both distributions
receive an isolated installation and CLI `--help` check.

The workflow publishes through the existing PyPI Trusted Publisher for this
repository, `release.yml`, and the `release` environment. Only after PyPI exposes
the exact, non-yanked artifact hashes does it upload those same bytes to a
GitHub draft and publish the release. Repository Actions must remain enabled.
Creating a GitHub release manually does not trigger PyPI publication.

For a transient failure, rerun **failed jobs** from the original run so its built
artifacts are reused. Already-published identical files are accepted; a partial
PyPI upload sends only missing files. Different hashes, yanked files, a moved tag
or unexpected assets stop the workflow. Never delete or retag a published
version to work around those checks, and never use `--clobber`.

A manual retry is also available with `gh workflow run release.yml --ref v2.0.0
-f tag_name=v2.0.0` (on one line). It must execute from the same tag; rebuilding
may produce different bytes, in which case publication stops for investigation.
No API-token fallback is configured.

## 🎨 UI/UX Guidelines

### CLI Design

- Use Rich library for enhanced terminal output
- Provide both simple and interactive modes
- Include helpful error messages and suggestions
- Support multiple output formats (JSON, CSV, OHLC, etc.)

### Color Schemes

- **Magenta/Purple**: Primary brand colors
- **Green**: Success, positive values
- **Red**: Errors, negative values
- **Blue**: Information, neutral values
- **Yellow**: Warnings, caution

## 📚 Documentation

### Code Documentation

- Use docstrings for all public functions and classes
- Include type hints for all function signatures
- Document complex algorithms and protocol details
- Provide usage examples in docstrings

### User Documentation

- Update README.md for user-facing changes
- Update CLAUDE.md for development guidance
- Include examples for new features
- Document configuration options

## 🤝 Community Guidelines

### Code of Conduct

- Be respectful and professional
- Welcome newcomers and help them get started
- Focus on constructive feedback
- Respect different perspectives and experience levels

### Communication

- Use GitHub Issues for bug reports and feature requests
- Use GitHub Discussions for questions and general discussion
- Be clear and concise in communication
- Include relevant context and examples

## 🙏 Recognition

Contributors will be recognized in:

- GitHub contributors list
- Release notes for significant contributions
- Documentation credits

Thank you for contributing to DexScraper! 🚀
