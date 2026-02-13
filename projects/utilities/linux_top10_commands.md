# Top 10 Most Useful Linux Commands

Essential commands every Linux user should know, with practical examples.

---

## 1. `find` — Search for Files

The most powerful file search tool.

```bash
# Find by name
find /home -name "*.txt"

# Find by name (case-insensitive)
find . -iname "readme*"

# Find files modified in last 24 hours
find . -mtime -1

# Find files larger than 100MB
find / -size +100M

# Find and execute command
find . -name "*.log" -exec rm {} \;

# Find and delete (faster)
find . -name "*.tmp" -delete

# Find empty files/directories
find . -empty

# Find by permissions
find /var -perm 777
```

---

## 2. `grep` — Search Text in Files

Pattern matching and text search.

```bash
# Basic search
grep "error" logfile.txt

# Case-insensitive
grep -i "warning" logfile.txt

# Recursive search in directory
grep -r "TODO" ./src/

# Show line numbers
grep -n "function" script.py

# Invert match (lines NOT containing)
grep -v "debug" app.log

# Count matches
grep -c "error" logfile.txt

# Show context (3 lines before/after)
grep -B3 -A3 "exception" logfile.txt

# Extended regex
grep -E "error|warning|critical" logfile.txt

# Only filenames
grep -l "password" *.conf
```

---

## 3. `awk` — Text Processing

Powerful pattern scanning and processing.

```bash
# Print specific column
awk '{print $1}' file.txt

# Print multiple columns
awk '{print $1, $3}' file.txt

# Custom delimiter
awk -F':' '{print $1}' /etc/passwd

# Filter by condition
awk '$3 > 100 {print $1, $3}' data.txt

# Sum a column
awk '{sum += $2} END {print sum}' numbers.txt

# Print line numbers
awk '{print NR, $0}' file.txt

# Replace text
awk '{gsub(/old/, "new"); print}' file.txt

# Print lines matching pattern
awk '/error/ {print}' logfile.txt
```

---

## 4. `sed` — Stream Editor

Find and replace, text transformation.

```bash
# Replace first occurrence per line
sed 's/old/new/' file.txt

# Replace all occurrences
sed 's/old/new/g' file.txt

# Replace in-place
sed -i 's/old/new/g' file.txt

# Delete lines matching pattern
sed '/pattern/d' file.txt

# Delete specific line
sed '5d' file.txt

# Delete range of lines
sed '10,20d' file.txt

# Print specific lines
sed -n '5,10p' file.txt

# Insert line before match
sed '/pattern/i\New line here' file.txt

# Multiple operations
sed -e 's/foo/bar/g' -e 's/baz/qux/g' file.txt
```

---

## 5. `xargs` — Build Commands from Input

Convert input into arguments.

```bash
# Basic usage
find . -name "*.txt" | xargs cat

# Handle spaces in filenames
find . -name "*.txt" -print0 | xargs -0 cat

# Limit arguments per command
echo "a b c d" | xargs -n 2 echo

# Parallel execution
find . -name "*.jpg" | xargs -P 4 -I {} convert {} {}.png

# Confirm before execution
echo "file1 file2" | xargs -p rm

# Replace string
ls *.txt | xargs -I {} mv {} backup/{}
```

---

## 6. `rsync` — Efficient File Sync

Copy and synchronize files.

```bash
# Basic copy
rsync -av source/ destination/

# Remote sync (SSH)
rsync -avz local/ user@server:/remote/path/

# Delete files not in source
rsync -av --delete source/ destination/

# Dry run (preview)
rsync -avn source/ destination/

# Exclude patterns
rsync -av --exclude='*.log' source/ dest/

# Show progress
rsync -av --progress large_file server:/path/

# Bandwidth limit (KB/s)
rsync -av --bwlimit=1000 source/ dest/

# Resume partial transfer
rsync -avP source/ dest/
```

---

## 7. `tar` — Archive Files

Create and extract archives.

```bash
# Create tar.gz archive
tar -czvf archive.tar.gz directory/

# Extract tar.gz
tar -xzvf archive.tar.gz

# Extract to specific directory
tar -xzvf archive.tar.gz -C /target/dir/

# List contents without extracting
tar -tzvf archive.tar.gz

# Create tar.bz2 (better compression)
tar -cjvf archive.tar.bz2 directory/

# Exclude files
tar -czvf archive.tar.gz --exclude='*.log' directory/

# Extract single file
tar -xzvf archive.tar.gz path/to/file.txt
```

---

## 8. `ps` / `top` / `htop` — Process Management

Monitor and manage processes.

```bash
# List all processes
ps aux

# Find specific process
ps aux | grep nginx

# Tree view
ps auxf

# Sort by memory
ps aux --sort=-%mem | head

# Sort by CPU
ps aux --sort=-%cpu | head

# Real-time monitoring
top

# Better alternative (if installed)
htop

# Kill process
kill <pid>
kill -9 <pid>              # Force kill

# Kill by name
pkill nginx
killall nginx
```

---

## 9. `curl` / `wget` — HTTP Requests & Downloads

Interact with web services.

```bash
# Download file
curl -O https://example.com/file.zip
wget https://example.com/file.zip

# Save with custom name
curl -o myfile.zip https://example.com/file.zip

# Follow redirects
curl -L https://short.url/abc

# POST request
curl -X POST -d "name=value" https://api.example.com

# POST JSON
curl -X POST -H "Content-Type: application/json" \
     -d '{"key":"value"}' https://api.example.com

# Headers only
curl -I https://example.com

# With authentication
curl -u user:pass https://api.example.com

# Download with resume
wget -c https://example.com/large-file.zip
```

---

## 10. `chmod` / `chown` — Permissions

Manage file permissions and ownership.

```bash
# Change permissions (symbolic)
chmod +x script.sh           # Add execute
chmod u+w file.txt           # User write
chmod go-r file.txt          # Remove group/other read

# Change permissions (numeric)
chmod 755 script.sh          # rwxr-xr-x
chmod 644 file.txt           # rw-r--r--
chmod 600 secret.key         # rw-------

# Recursive
chmod -R 755 directory/

# Change owner
chown user file.txt
chown user:group file.txt

# Recursive ownership
chown -R user:group directory/

# Copy permissions from another file
chmod --reference=ref_file target_file
```

---

## Bonus: Command Combinations

Real-world examples combining multiple commands:

```bash
# Find large files
find / -size +100M -exec ls -lh {} \; 2>/dev/null

# Count lines of code
find . -name "*.py" | xargs wc -l

# Search and replace across files
find . -name "*.txt" -exec sed -i 's/old/new/g' {} \;

# Monitor log in real-time
tail -f /var/log/syslog | grep --line-buffered "error"

# Disk usage by directory
du -sh */ | sort -hr | head -10

# Find duplicate files (by size)
find . -type f -exec md5sum {} \; | sort | uniq -d -w32

# Backup with timestamp
tar -czvf "backup-$(date +%Y%m%d-%H%M%S).tar.gz" /data/

# Process CSV column
cat data.csv | cut -d',' -f2 | sort | uniq -c | sort -rn
```

---

## Quick Reference Table

| Command | Purpose | Remember |
|---------|---------|----------|
| `find` | Search files | `-name`, `-exec` |
| `grep` | Search text | `-r`, `-i`, `-n` |
| `awk` | Column processing | `'{print $1}'` |
| `sed` | Find/replace | `'s/old/new/g'` |
| `xargs` | Pipe to args | `-I {}`, `-P` |
| `rsync` | Smart copy | `-avz`, `--delete` |
| `tar` | Archive | `-czvf`, `-xzvf` |
| `ps`/`top` | Processes | `aux`, `htop` |
| `curl` | HTTP | `-X`, `-d`, `-H` |
| `chmod` | Permissions | `755`, `644` |
