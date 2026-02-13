#!/bin/bash
# Disk Usage Monitor
# Alerts when any partition exceeds 80% usage

THRESHOLD=80
LOG_FILE="${HOME}/.disk_monitor.log"

# Colors for terminal output
RED='\033[0;31m'
YELLOW='\033[1;33m'
GREEN='\033[0;32m'
NC='\033[0m' # No Color

# Function to log messages
log_message() {
    local level="$1"
    local message="$2"
    local timestamp=$(date '+%Y-%m-%d %H:%M:%S')
    echo "[${timestamp}] [${level}] ${message}" >> "$LOG_FILE"
}

# Function to send alert (customize as needed)
send_alert() {
    local partition="$1"
    local usage="$2"
    local message="WARNING: Partition ${partition} is ${usage}% full (threshold: ${THRESHOLD}%)"
    
    # Log the alert
    log_message "ALERT" "$message"
    
    # Terminal output with color
    echo -e "${RED}${message}${NC}"
    
    # Optional: Send desktop notification (if notify-send is available)
    if command -v notify-send &> /dev/null; then
        notify-send -u critical "Disk Usage Alert" "$message"
    fi
    
    # Optional: Send email (uncomment and configure if needed)
    # echo "$message" | mail -s "Disk Usage Alert - $(hostname)" admin@example.com
    
    # Optional: Send to Telegram via nanobot (uncomment if integrated)
    # curl -s -X POST "https://api.telegram.org/bot<TOKEN>/sendMessage" \
    #     -d "chat_id=<CHAT_ID>" \
    #     -d "text=${message}"
}

# Main monitoring function
monitor_disk() {
    local alert_triggered=false
    
    echo -e "${GREEN}Disk Usage Monitor - Threshold: ${THRESHOLD}%${NC}"
    echo "=========================================="
    log_message "INFO" "Starting disk usage check"
    
    # Get disk usage (exclude tmpfs, devtmpfs, etc.)
    # Using POSIX-compliant method to parse df output
    df -H -x tmpfs -x devtmpfs -x squashfs -x overlay 2>/dev/null | \
    while read -r filesystem size used avail usage_percent mounted_on; do
        # Skip header line
        [[ "$filesystem" == "Filesystem" ]] && continue
        
        # Extract percentage number (remove % sign)
        usage_num=${usage_percent%\%}
        
        # Check if usage is a valid number and exceeds threshold
        if [[ "$usage_num" =~ ^[0-9]+$ ]] && [ "$usage_num" -ge "$THRESHOLD" ]; then
            send_alert "$mounted_on" "$usage_num"
            alert_triggered=true
        fi
        
        # Display status
        if [[ "$usage_num" =~ ^[0-9]+$ ]] && [ "$usage_num" -ge "$THRESHOLD" ]; then
            echo -e "${RED}${mounted_on}: ${usage_percent} USED${NC}"
        elif [[ "$usage_num" =~ ^[0-9]+$ ]] && [ "$usage_num" -ge $((THRESHOLD - 10)) ]; then
            echo -e "${YELLOW}${mounted_on}: ${usage_percent} USED${NC}"
        else
            echo -e "${GREEN}${mounted_on}: ${usage_percent} USED${NC}"
        fi
    done
    
    echo "=========================================="
    log_message "INFO" "Disk usage check completed"
}

# Check if running interactively
if [ -t 0 ]; then
    monitor_disk
else
    # Non-interactive mode (for cron) - no colors
    RED=''
    YELLOW=''
    GREEN=''
    NC=''
    monitor_disk
fi

exit 0
