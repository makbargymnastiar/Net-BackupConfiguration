# Oxidized Node Manager

Network device configuration backup management system, built on Oxidized, providing Web UI for node management and status monitoring.

## Changelog

> 📋 **Full changelog: [CHANGELOG.md](CHANGELOG.md)**

### Unreleased

- Backup results are validated against returned configuration; Backup History supports Full View; sessions expire after 15 minutes idle and protect all configuration APIs.
- Backup History and Compare now read configs by exact Git commit from each group repository and wait for backup commits to complete; scrollbars are confined to the config text areas.
- Activity Log counts modified lines separately; Compare badges cycle through changes; right-side device management uses a single-open accordion and replaces the Activity Log while active.
- Manual backups wait for Oxidized's final completion time and status (up to 30 seconds); node edits validate the port, sync nodes.csv, and report reload results; device-panel accordions start collapsed.
- Activity Log backfills missed scheduled backups from Oxidized group Git history, deduplicates by device within 60 seconds, and preserves commit times and change counts; the right-side device panel removes Load Config, and Backup History's View opens the full config in the main content area.
- Compare accurately counts paired lines in replace blocks as modified and extra lines as added/removed; change badges cycle through matching positions in both panes.
- Compare jumps use pane-relative coordinates and prevent scroll synchronization from interrupting animation; device/history views fill the right panel and hide Activity Log, accordions collapse immediately, and edit/schedule forms keep only Save.
- Compare OLD/NEW headers show side-specific change counts; badge clicks cycle through hunks and keep the active hunk marked, and closing the right panel closes the center viewer/compare. Settings includes a Notifications Beta preview; delivery channels are still Coming Soon.

### v1.2.0 (2026-04-21) ⚠️ MAJOR UPGRADE

> **🔴 Core Refactoring**: This release includes application architecture refactoring, complete UI rewrite, and new API modules.

#### New Features

- **Complete Frontend Refactoring** - Split 3000+ lines of inline HTML from `app.py` into separate `templates/` and `static/` directories
  - `templates/dashboard.html` - New Dashboard page (node management, version history, config comparison)
  - `templates/login.html` - Standalone login page
  - `templates/force_change_password.html` - Force change password page
  - `static/css/*.css` - Separate stylesheets
  - `static/js/dashboard.js` (1747 lines) - Dashboard JavaScript logic
  - `static/js/i18n.js` (557 lines) - Internationalization support (EN/ZH toggle)

- **New API Modules**: Groups API, Credentials API, Models API, Config API
- **New Pages Blueprint** - `routes/pages.py`
- **New Config Service** - `services/config_service.py`
- **New Group Model** - `models/group.py`

#### Bug Fixes

- **Oxidized OID Cache Stale Fix** - New `epoch` parameter reads git repo directly, bypassing Oxidized's in-memory cache
- **Version History Time Parsing Fix** - Dashboard converts ISO time to Unix epoch before API calls
- **Logout Redirect Fix** - `redirect(url_for('pages.login'))` instead of hardcoded `/login`

#### Improvements

- Removed `huaweissh.rb`, unified `model/huawei.rb`
- `nginx-proxy.conf` gzip compression enabled
- All README files updated with full changelog

### v1.2.2 (2026-04-23) 📝 Documentation Fix

- **SECURITY.md Added Chinese Version** - Bilingual project: all对外文档 must be Chinese/English bilingual. Alert #21, risk assessment, and alternatives now in bilingual table format.
- **README_en/zh Project Structure Synced** - Added missing v1.2.0 files to project structure sections.

### v1.2.1 (2026-04-23) 🔒 Security Fix

> Fixed 21 instances of `py/stack-trace-exposure` and 1 instance of `py/clear-text-logging-sensitive-data`. Alert #21 (`py/clear-text-storage-sensitive-data`) is an Oxidized design decision — permanently wontfix. See `SECURITY.md`.

- **API Error Information Exposure Fix (Batch 1)** - Replaced `str(e)` in API error handlers with generic messages. Files: `config_api.py` (11), `auth.py` (2), `nodes.py` (2), `groups_api.py` (3).
- **API Error Information Exposure Fix (Batch 2)** - Removed `as e` from `except Exception as e:` blocks; replaced `result["error"]` with `"Backup failed"` (`oxidized_api.py`); replaced `str(e)` with `"Backup request failed"` (`oxidized_service.py`); removed `print(password)` plain-text logging (`database.py`).
- **YAML Error Detail Exposure Fix** - `validate_yaml()` was returning `str(yaml_error)` in the `errors` field. Now returns generic `"Invalid YAML configuration"` (`config_service.py`).
- **Alert #21 Wontfix** - `py/clear-text-storage-sensitive-data` is by design. Oxidized config must store credentials in plain text for device authentication. See `SECURITY.md`.

### v1.0.0 (2026-01-10)

- Initial release
- Node management and status monitoring
- Configuration version comparison
- Credential management
- Custom Huawei device model support

---

## Features

- **Node Management** - Add, edit, delete network device nodes
- **Real-time Status Monitoring** - View Oxidized backup status and history
- **Configuration Comparison** - View device configuration version differences
- **Credential Management** - Centralized management of device access credentials
- **Model Management** - Support for 100+ network device models
- **One-click Restart** - Restart Oxidized container via UI to load new configuration
- **Validated Backup Results and History Full View** - Only valid configurations count as successful; read and copy complete historical configs in the main content area
- **Oxidized Result Synchronization** - Manual backups wait for the final status; device edits validate ports and report config synchronization and service reload results
- **Secure Sessions** - Automatic logout after 15 minutes idle, authenticated configuration APIs, and server-side session invalidation on logout

## System Architecture

```
┌─────────────────┐     ┌─────────────────┐
│   Browser       │────▶│  nginx-proxy    │
│   :8080        │◀────│                 │
└─────────────────┘     └────────┬────────┘
                                │
                    ┌──────────┴──────────┐
                    │                     │
              ┌─────▼─────┐        ┌──────▼──────┐
              │Node Manager│        │  Oxidized   │
              │  (Flask)   │◀──────▶│  (Backup)   │
              │   :5000    │        │    :8888    │
              └─────┬─────┘        └──────┬──────┘
                    │                     │
                    │            ┌────────┴────────┐
                    │            │  SQLite DB       │
                    │            │  (nodes.db)      │
                    │            └────────────────┘
                    │
          ┌─────────┴─────────┐
          │/var/run/docker.sock│
          └───────────────────┘
```

## Project Structure

```
oxidized-node-manager/
├── docker-compose.yml            # Docker Compose configuration
├── nginx-proxy.conf              # Nginx reverse proxy configuration (with gzip)
├── package_deploy.sh            # One-click deployment script
├── scripts/build-css.sh        # Build Tailwind CSS (no Node.js needed)
├── .env.template                # Environment variables template
│
├── node_manager/                # Flask Web Application
│   ├── app.py                   # Main application entry
│   ├── database.py              # SQLite database operations
│   ├── models/                  # Data models
│   │   ├── node.py             # Node model
│   │   ├── user.py             # User model (bcrypt auth)
│   │   └── group.py            # Device group model (v1.2.0 new)
│   ├── routes/                  # Flask blueprints
│   │   ├── auth.py             # Authentication & user management
│   │   ├── nodes.py            # Node CRUD operations
│   │   ├── oxidized_api.py     # Oxidized API integration
│   │   ├── pages.py            # Page routing blueprint (v1.2.0 new)
│   │   ├── config_api.py       # Oxidized config API (v1.2.0 new)
│   │   ├── credentials_api.py  # Device credential API (v1.2.0 new)
│   │   ├── groups_api.py       # Device group API (v1.2.0 new)
│   │   ├── models_api.py       # Device model API (v1.2.0 new)
│   │   ├── activity_log_api.py # Activity Log API
│   │   └── notifications_api.py # Slack / Telegram / Email notification settings
│   ├── services/                # Business logic services
│   │   ├── docker_service.py   # Docker container operations
│   │   ├── oxidized_service.py # Oxidized API client
│   │   ├── config_service.py  # Oxidized config service (v1.2.0 new)
│   │   ├── activity_log_service.py # Activity Log file (7-day retention)
│   │   └── notification_service.py # Sends backup alerts
│   ├── static/                  # Static resources (v1.2.0 refactored)
│   │   ├── src/                 # Tailwind sources (edit these)
│   │   │   ├── app.css          # Tailwind entry, theme and components
│   │   │   └── legacy.css       # Older styles for not-yet-migrated pages
│   │   ├── css/
│   │   │   ├── app.css          # Built output (run scripts/build-css.sh)
│   │   │   ├── login.css
│   │   │   └── force_change_password.css
│   │   └── js/
│   │       └── dashboard.js     # Dashboard logic (v1.2.0 new)
│   ├── templates/               # HTML templates (v1.2.0 refactored)
│   │   ├── dashboard.html
│   │   ├── login.html
│   │   └── force_change_password.html
│   └── tests/                   # Unit tests (pytest)
│
└── oxidized-config/             # Oxidized Configuration
    ├── config                   # Oxidized main config
    ├── credentials.json        # Device credentials
    ├── models.json              # Enabled device models
    ├── nodes.db                # SQLite database
    ├── input/                   # Custom input scripts (reserved)
    └── model/                   # Custom model scripts
        └── huawei.rb            # Huawei model
```

## Quick Deployment

### One-click Deployment (Recommended)

```bash
# 1. Download and extract deployment package
unzip oxidized-node-manager.zip
cd oxidized-node-manager

# 2. Set execute permissions
chmod +x package_deploy.sh

# 3. Run deployment script
sudo ./package_deploy.sh
```

### Manual Deployment

```bash
# 1. Install Docker
curl -fsSL https://get.docker.com | sh

# 2. Create directory
mkdir -p /opt/oxidized-node-manager
cd /opt/oxidized-node-manager

# 3. Copy files
cp -r /path/to/deployment-package/* .

# 4. Configure environment variables
cp .env.template .env
nano .env  # Modify passwords

# 5. Start services
docker-compose up -d
```

## Access Addresses

| Service | Address | Description |
|---------|---------|------------|
| Node Manager UI | http://IP:8080 | Node management interface |
| Oxidized API | http://IP:8888 | Oxidized API |
| Oxidized Web | http://IP:8888 | Oxidized Web UI |

## Default Accounts

### Node Manager (Flask Web UI) - http://IP:8080

- Username: `admin`
- Password: `ADMIN_DEFAULT_PASSWORD` env var (default `admin123`)
- **Mandatory password change on first login**
- Stored in SQLite database `oxidized-config/nodes.db` users table

### Oxidized Web UI - http://IP:8888

- Username: `OXIDIZED_USER` in `.env` (default admin)
- Password: `OXIDIZED_PASSWORD` in `.env`

> **Important:** Please change default passwords immediately after first deployment!

## Common Commands

```bash
# Enter deployment directory
cd /opt/oxidized-node-manager

# View container status
docker-compose ps

# View logs
docker-compose logs -f
docker-compose logs -f oxidized-node-manager

# Restart services
docker-compose restart

# Stop services
docker-compose down

# Update code
git pull
docker-compose up -d

# Manually sync CSV (if needed)
docker exec oxidized-node-manager python -c "from database import ensure_csv_synced; ensure_csv_synced()"
```

## Data Backup

Key files to backup:

```bash
# Package backup
cd /opt/oxidized-node-manager
tar -czvf oxidized-backup-$(date +%Y%m%d).tar.gz \
  oxidized-config/credentials.json \
  oxidized-config/users.json \
  oxidized-config/nodes.db \
  oxidized-config/config

# Backup to remote server
scp oxidized-backup-*.tar.gz user@backup-server:/path/to/backups/
```

## Data Recovery

```bash
# 1. Stop services
cd /opt/oxidized-node-manager
docker-compose down

# 2. Restore files
tar -xzvf oxidized-backup-20240115.tar.gz

# 3. Restart services
docker-compose up -d
```

## Development

### Local Development

```bash
# 1. Enter app directory
cd node_manager

# 2. Install dependencies
pip install flask requests bcrypt pytest

# 3. Run tests
pytest tests/ -v

# 4. Start development server
python app.py
```

### Docker Development

```bash
# Build and start
docker-compose up -d

# View logs
docker-compose logs -f oxidized-node-manager

# Enter container
docker exec -it oxidized-node-manager /bin/bash
```

## Custom Huawei Device Model

The system provides custom Model and Input scripts for Huawei network devices.

### Huawei Model (`oxidized-config/model/huawei.rb`)

Oxidized model definition for Huawei devices, parsing command-line output format:

```ruby
class Huawei < Oxidized::Model
  prompt /^<.*>$/
  comment "# "

  cmd 'display current-configuration' do |cfg|
    lines = cfg.each_line.reject { |line| line =~ /---- More ----/ }.join
    lines
  end

  cfg :ssh do
    post_login "screen-length 0 temporary"
    pre_logout "quit"
  end
end
```

#### Features

| Feature | Description |
|---------|-------------|
| `prompt` | Match Huawei device prompt format `<XXX>` |
| `display current-configuration` | Get complete running configuration |
| `screen-length 0 temporary` | Disable output pagination |
| `---- More ----` filter | Auto-filter pagination prompt |
| `pre_logout "quit"` | Execute quit before logout |

### Huawei Model Features

The `huawei.rb` model integrates all necessary features for Huawei device backup:

| Feature | Description |
|--------|-------------|
| Non-standard SSH port | Support via `vars:ssh_port` in CSV configuration |
| Legacy SSH algorithm | Uses `diffie-hellman-group-exchange-sha1` for older devices |
| `display version` | Captures system version info with `#` comment prefix |
| `display device` | Captures device info with `#` comment prefix |
| `display current-configuration` | Gets complete running configuration |
| `screen-length 0 temporary` | Disables output pagination |
| `---- More ----` filter | Auto-filters pagination prompts |

### Usage

When adding a Huawei device in Node Manager, select model `huawei`, and the system will automatically use these custom scripts for configuration backup.

### Compatible Devices

Huawei VRP (Versatile Routing Platform) system devices:

- S Series switches (S5700, S6700, S9700, etc.)
- AR Series routers
- AC controllers
- Other Huawei devices supporting `display current-configuration`

## Supported Device Models

Support for 100+ network device models, including but not limited to:

- Cisco (IOS, IOS-XE, IOS-XR, NX-OS, ASA, AireOS, Meraki)
- Juniper (JunOS, ScreenOS)
- Huawei (VRP)
- HP/Aruba (ProCurve, Comware)
- Arista (EOS)
- MikroTik (RouterOS)
- Fortinet (FortiOS)
- Palo Alto (PAN-OS)
- Dell, Ubiquiti, VyOS

## Troubleshooting

### Container Cannot Start

```bash
# View detailed logs
docker-compose logs oxidized-node-manager

# Check port usage
netstat -tlnp | grep -E '8080|8888|5000'
```

### Oxidized Backup Failed

```bash
# Check Oxidized configuration
docker exec oxidized cat /oxidized_config/config

# Test SSH connection
docker exec oxidized ssh -v -p 22 user@device-ip

# View Oxidized logs
docker exec oxidized cat /home/oxidized/.config/oxidized/logs/oxidized.log
```

### CSV Out of Sync

```bash
# Manually trigger sync
docker exec oxidized-node-manager python -c "from database import ensure_csv_synced; ensure_csv_synced()"

# Check CSV content
docker exec oxidized-node-manager cat /oxidized_config/nodes.csv
```

## Security Recommendations

1. **Change default passwords** - Modify passwords in `.env` immediately after deployment
2. **Restrict port access** - Use firewall to restrict ports 8080/8888 in production
3. **Enable HTTPS** - Use nginx reverse proxy + SSL certificate
4. **Regular backup** - Establish backup strategy and perform regular backups
5. **Enable Secure cookies** - Set `SESSION_COOKIE_SECURE=true` in `.env` when deploying over HTTPS

## License

MIT License

## References

- [Oxidized Official Documentation](https://github.com/ytti/oxidized)
- [Flask Documentation](https://flask.palletsprojects.com/)
- [Docker Documentation](https://docs.docker.com/)
