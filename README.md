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

### 3. Run FastAPI Application
```bash
cd backend
uvicorn app.main:app --reload --port 8000
```

Access API health at: `http://localhost:8000/api/health`

### 4. Run Tests
```bash
cd backend
pytest tests/ -v
```
