# WPFleet

WPFleet is a centralized WordPress Fleet Management platform designed for managing multi-instance WordPress deployments on AWS.

## Architecture & Monorepo Structure

```
wpfleet/
├── backend/                  # FastAPI backend application
│   ├── alembic/              # Database migrations
│   │   └── versions/
│   ├── app/                  # Application code
│   │   ├── api/              # API routers and endpoints
│   │   ├── core/             # Core utilities, security, config, audit
│   │   ├── jobs/             # Job engine & state machine
│   │   ├── models/           # SQLAlchemy models
│   │   ├── services/         # AWS discovery, SSM execution, sync/promotion services
│   │   └── main.py           # FastAPI entry point
│   ├── tests/                # Test suite
│   │   └── RESULTS.md        # Test execution log
│   ├── pyproject.toml        # Python project configuration
│   └── requirements.txt      # Dependencies
├── frontend/                 # Static UI served by FastAPI
│   ├── css/                  # Stylesheets
│   ├── js/                   # Vanilla JS modules
│   └── pages/                # HTML pages and templates
├── scripts/                  # SSM shell scripts
├── deploy/                   # Systemd service and deployment scripts
└── docs/                     # Documentation and architecture guides
```

## Quick Start (Local Development)

### 1. Set up Python Environment
```bash
python -m venv .venv
.venv\Scripts\activate  # On Windows
# or: source .venv/bin/activate  # On Linux/macOS

pip install -r backend/requirements.txt
```

### 2. Configure Environment
```bash
cp .env.example .env
```

### 3. First Run (Bootstrap User)
Before logging in, create the initial administrator user account using the bootstrap script:
```bash
python scripts/create_user.py --username admin --password "YourStrongPassword123!"
```
If `--password` is omitted, you will be prompted securely without echoing to shell history:
```bash
python scripts/create_user.py --username admin
```

Options:
- `--username`: Account username (required).
- `--password`: Account password (minimum 12 characters; securely prompted if omitted).
- `--role`: User role (`admin` or `operator`, default: `admin`).
- `--database-url`: Database connection URL (default from `DATABASE_URL` setting).
- `--force`: Bypass the 12-character minimum password length guard.
- `--update-password`: Update the password of an existing user.
- `--unlock`: Unlock a locked user account (e.g., `python scripts/create_user.py --unlock <username>`).

### 4. Run FastAPI Application
```bash
cd backend
uvicorn app.main:app --reload --port 8000
```

Access API health at: `http://localhost:8000/api/health`

### 5. Run Tests
```bash
cd backend
pytest tests/ -v
```

