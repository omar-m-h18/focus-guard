#!/usr/bin/env bash
# check_constraints.sh - Verify focus-guard complies with AGENTS.md constraints

REPO_ROOT="$(cd "$(dirname "$0")/.." && pwd)"

echo "Checking constraint compliance for focus-guard..."

PYTHON_BIN="python3"
if ! command -v "$PYTHON_BIN" >/dev/null 2>&1; then
    PYTHON_BIN="python"
fi

# 1. Offline guarantee: no network imports (AST scan catches from-imports/aliases)
echo "1. Checking for forbidden network imports (AST import scan)..."
if "$PYTHON_BIN" - "$REPO_ROOT/focus_guard" <<'PY'
import ast
import pathlib
import sys

BANNED = {"socket", "urllib", "http", "requests"}
root = pathlib.Path(sys.argv[1])
hits = []
for path in sorted(root.rglob("*.py")):
    if "__pycache__" in path.parts:
        continue
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    except SyntaxError as exc:
        print(f"{path}:{exc.lineno}: cannot parse: {exc.msg}")
        hits.append(str(path))
        continue
    for node in ast.walk(tree):
        names = []
        if isinstance(node, ast.Import):
            names = [alias.name.split(".")[0] for alias in node.names]
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            names = [node.module.split(".")[0]]
        for name in names:
            if name in BANNED:
                hits.append(f"{path}:{getattr(node, 'lineno', '?')}: {name}")
if hits:
    print("\n".join(hits))
    sys.exit(1)
PY
then
    echo "✅ No forbidden network imports found"
else
    echo "❌ FOUND forbidden network imports (socket/urllib/http/requests)!"
    exit 1
fi

# 2. No root/privileged ops; no /dev/input reads
echo "2. Checking for privileged operations..."
if grep -rE --include="*.py" -e '/dev/input' -e 'sudo' "$REPO_ROOT/focus_guard" | grep -v "__pycache__" > /dev/null; then
    echo "❌ FOUND privileged operations or /dev/input reads!"
    grep -rE --include="*.py" -e '/dev/input' -e 'sudo' "$REPO_ROOT/focus_guard"
    exit 1
else
    echo "✅ No privileged operations or /dev/input reads found"
fi

# 3. Subprocess calls must stay list-form (no shell=True, no string interpolation)
echo "3. Checking subprocess usage in source code..."
if grep -rE --include="*.py" "subprocess.*shell=True" "$REPO_ROOT/focus_guard" | grep -v "__pycache__" > /dev/null; then
    echo "❌ FOUND shell=True usage!"
    grep -rE --include="*.py" "subprocess.*shell=True" "$REPO_ROOT/focus_guard"
    exit 1
else
    echo "✅ No shell=True usage found"
fi

# Check for string interpolation with format() inside subprocess calls
if grep -rE --include="*.py" "subprocess.*format" "$REPO_ROOT/focus_guard" | grep -v "__pycache__" > /dev/null; then
    echo "❌ FOUND format() used with subprocess calls!"
    grep -rE --include="*.py" "subprocess.*format" "$REPO_ROOT/focus_guard"
    exit 1
else
    echo "✅ No format()-based string interpolation in subprocess calls"
fi

# 4. State/log live in ~/.local/state/focus-guard/ (state.json, log.jsonl)
echo "4. Checking state/log paths..."
if grep -r --include="*.py" --exclude-dir="__pycache__" "~/.local/state/focus-guard" "$REPO_ROOT/focus_guard" | grep -q "state.json\|log.jsonl"; then
    echo "✅ State/log paths found in codebase"
else
    echo "❌ State/log paths not found in codebase!"
    exit 1
fi

# Check for log rotation mechanisms (should not exist in source)
if grep -rE --include="*.py" -e "logrotate" "$REPO_ROOT/focus_guard" | grep -v "__pycache__" > /dev/null; then
    echo "❌ FOUND log rotation mechanisms!"
    grep -rE --include="*.py" -e "logrotate" "$REPO_ROOT/focus_guard"
    exit 1
fi

echo "✅ All constraints verified successfully!"
exit 0
