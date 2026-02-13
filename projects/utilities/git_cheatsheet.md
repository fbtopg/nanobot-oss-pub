# Git Cheat Sheet

## Setup & Config

```bash
# Set identity
git config --global user.name "Your Name"
git config --global user.email "you@example.com"

# Set default branch name
git config --global init.defaultBranch main

# Enable colors
git config --global color.ui auto

# Set default editor
git config --global core.editor "vim"

# List all config
git config --list
```

## Creating Repositories

```bash
# Initialize new repo
git init

# Clone existing repo
git clone <url>
git clone <url> <directory>      # Clone into specific folder
git clone --depth 1 <url>        # Shallow clone (latest commit only)
```

## Basic Workflow

```bash
# Check status
git status
git status -s                    # Short format

# Stage changes
git add <file>                   # Stage specific file
git add .                        # Stage all changes
git add -p                       # Interactive staging (patch mode)

# Commit
git commit -m "message"          # Commit with message
git commit -am "message"         # Stage tracked + commit
git commit --amend               # Modify last commit

# View history
git log                          # Full log
git log --oneline                # Compact view
git log --graph --oneline        # With branch graph
git log -p                       # With diffs
git log --since="2 weeks ago"    # Time-filtered
```

## Branching

```bash
# List branches
git branch                       # Local branches
git branch -r                    # Remote branches
git branch -a                    # All branches

# Create branch
git branch <name>                # Create branch
git checkout -b <name>           # Create and switch
git switch -c <name>             # Create and switch (modern)

# Switch branches
git checkout <branch>
git switch <branch>              # Modern alternative

# Delete branch
git branch -d <name>             # Safe delete (merged only)
git branch -D <name>             # Force delete

# Rename branch
git branch -m <old> <new>
git branch -m <new>              # Rename current branch
```

## Merging & Rebasing

```bash
# Merge
git merge <branch>               # Merge branch into current
git merge --no-ff <branch>       # Force merge commit
git merge --squash <branch>      # Squash all commits

# Rebase
git rebase <branch>              # Rebase current onto branch
git rebase -i HEAD~3             # Interactive rebase (last 3 commits)
git rebase --abort               # Cancel rebase
git rebase --continue            # Continue after resolving conflicts

# Cherry-pick
git cherry-pick <commit>         # Apply specific commit
git cherry-pick -n <commit>      # Apply without committing
```

## Remote Operations

```bash
# Manage remotes
git remote -v                    # List remotes
git remote add <name> <url>      # Add remote
git remote remove <name>         # Remove remote
git remote rename <old> <new>    # Rename remote

# Fetch & Pull
git fetch                        # Download changes (don't merge)
git fetch --all                  # Fetch all remotes
git pull                         # Fetch + merge
git pull --rebase                # Fetch + rebase

# Push
git push                         # Push current branch
git push -u origin <branch>      # Push and set upstream
git push --force                 # Force push (⚠️ dangerous)
git push --force-with-lease      # Safer force push
git push --tags                  # Push all tags
```

## Undoing Changes

```bash
# Discard working directory changes
git checkout -- <file>           # Restore file (old way)
git restore <file>               # Restore file (modern)

# Unstage
git reset HEAD <file>            # Unstage (old way)
git restore --staged <file>      # Unstage (modern)

# Reset commits
git reset --soft HEAD~1          # Undo commit, keep staged
git reset --mixed HEAD~1         # Undo commit, unstage (default)
git reset --hard HEAD~1          # Undo commit, discard changes

# Revert (safe for shared history)
git revert <commit>              # Create inverse commit

# Recover
git reflog                       # View all HEAD movements
git checkout <reflog-hash>       # Recover lost commit
```

## Stashing

```bash
git stash                        # Stash changes
git stash save "message"         # Stash with description
git stash -u                     # Include untracked files
git stash list                   # List stashes
git stash pop                    # Apply and remove latest
git stash apply                  # Apply without removing
git stash drop                   # Remove latest stash
git stash clear                  # Remove all stashes
```

## Inspection & Comparison

```bash
# Diff
git diff                         # Working vs staged
git diff --staged                # Staged vs last commit
git diff <branch1> <branch2>     # Compare branches
git diff <commit1> <commit2>     # Compare commits

# Blame
git blame <file>                 # Who changed each line
git blame -L 10,20 <file>        # Specific line range

# Show
git show <commit>                # Show commit details
git show <commit>:<file>         # Show file at commit
```

## Tags

```bash
git tag                          # List tags
git tag <name>                   # Create lightweight tag
git tag -a <name> -m "message"   # Create annotated tag
git tag -d <name>                # Delete local tag
git push origin --delete <tag>   # Delete remote tag
```

## Advanced

```bash
# Bisect (find bug-introducing commit)
git bisect start
git bisect bad                   # Current is bad
git bisect good <commit>         # Known good commit
git bisect reset                 # End bisect

# Submodules
git submodule add <url>          # Add submodule
git submodule update --init      # Initialize submodules
git submodule update --recursive # Update all nested

# Worktrees (multiple working directories)
git worktree add <path> <branch> # Create worktree
git worktree list                # List worktrees
git worktree remove <path>       # Remove worktree

# Clean
git clean -n                     # Dry run
git clean -f                     # Remove untracked files
git clean -fd                    # Remove untracked files + directories
```

## Useful Aliases

Add to `~/.gitconfig`:

```ini
[alias]
    st = status -s
    co = checkout
    br = branch
    ci = commit
    lg = log --oneline --graph --decorate
    last = log -1 HEAD
    unstage = reset HEAD --
    undo = reset --soft HEAD~1
    amend = commit --amend --no-edit
    wip = !git add -A && git commit -m "WIP"
```

## .gitignore Patterns

```gitignore
# Ignore specific file
secret.txt

# Ignore by extension
*.log
*.tmp

# Ignore directory
node_modules/
__pycache__/

# Negate (don't ignore)
!important.log

# Ignore in any directory
**/build/

# Ignore only in root
/config.local
```
