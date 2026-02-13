#!/bin/bash
# =============================================================================
# nanobot-oss-pub Systemd Service Installer
# =============================================================================
# Must be run as root

set -e

if [ "$EUID" -ne 0 ]; then
    echo "❌ This script must be run as root (use sudo)"
    exit 1
fi

INSTALL_DIR="/opt/nanobot-oss-pub"
SERVICE_FILE="systemd/nanobot.service"

# Check if install directory exists
if [ ! -d "$INSTALL_DIR" ]; then
    echo "❌ Install directory not found: $INSTALL_DIR"
    echo "Please run setup.sh first or clone the repository to $INSTALL_DIR"
    exit 1
fi

echo "🔧 Installing nanobot systemd service..."

# Create service user if it doesn't exist
if ! id -u nanobot &>/dev/null; then
    echo "👤 Creating nanobot user..."
    useradd -r -s /bin/false -d $INSTALL_DIR nanobot
fi

# Create required directories
mkdir -p /var/lib/nanobot
mkdir -p /var/log/nanobot
chown nanobot:nanobot /var/lib/nanobot
chown nanobot:nanobot /var/log/nanobot

# Copy and customize service file
echo "📄 Installing service file..."
cp "$INSTALL_DIR/$SERVICE_FILE" /etc/systemd/system/nanobot.service

# Set permissions
chown -R nanobot:nanobot $INSTALL_DIR
chmod 750 $INSTALL_DIR
chmod 640 /etc/systemd/system/nanobot.service

# Reload systemd
systemctl daemon-reload

# Enable service (don't start yet, user needs to configure .env)
systemctl enable nanobot

echo ""
echo "✅ Service installed successfully!"
echo ""
echo "Next steps:"
echo "  1. Configure /opt/nanobot-oss-pub/.env with your API keys"
echo "  2. Start service: sudo systemctl start nanobot"
echo "  3. Check status: sudo systemctl status nanobot"
echo "  4. View logs: sudo journalctl -u nanobot -f"
echo ""
