#!/usr/bin/env bash
# check_constraints.sh - Verify focus-guard complies with AGENTS.md constraints

echo "Checking constraint compliance for focus-guard..."

# 1. Offline guarantee: no network imports (socket/urllib/http/requests)
echo "1. Checking for forbidden network imports (import statements only)..."
if grep -rE --include="*.py" "^import.*socket|^import.*urllib|^import.*http|^import.*requests" /home/omar/programming/focus-guard/ --exclude-dir=tests | grep -v "__pycache__" > /dev/null; then
    echo "❌ FOUND forbidden network imports!"
    grep -rE --include="*.py" "^import.*socket|^import.*urllib|^import.*http|^import.*requests" /home/omar/programming/focus-guard/ --exclude-dir=tests
    exit 1
else
    echo "✅ No forbidden network imports found"
fi

# 2. No root/privileged ops; no /dev/input reads
echo "2. Checking for privileged operations..."
if grep -rE --include="*.py" -e '/dev/input' -e 'sudo' /home/omar/programming/focus-guard/ --exclude-dir=tests | grep -v "__pycache__" > /dev/null; then
    echo "❌ FOUND privileged operations or /dev/input reads!"
    grep -rE --include="*.py" -e '/dev/input' -e 'sudo' /home/omar/programming/focus-guard/ --exclude-dir=tests
    exit 1
else
    echo "✅ No privileged operations or /dev/input reads found"
fi

# 3. Subprocess calls must stay list-form (no shell=True, no string interpolation)
echo "3. Checking subprocess usage in source code..."
if grep -rE --include="*.py" "subprocess.*shell=True" /home/omar/programming/focus-guard/ --exclude-dir=tests | grep -v "__pycache__" > /dev/null; then
    echo "❌ FOUND shell=True usage!"
    grep -rE --include="*.py" "subprocess.*shell=True" /home/omar/programming/focus-guard/ --exclude-dir=tests
    exit 1
else
    echo "✅ No shell=True usage found"
fi

# Check for string interpolation with format() inside subprocess calls
if grep -rE --include="*.py" "subprocess.*format" /home/omar/programming/focus-guard/ --exclude-dir=tests | grep -v "__pycache__" > /dev/null; then
    echo "❌ FOUND format() used with subprocess calls!"
    grep -rE --include="*.py" "subprocess.*format" /home/omar/programming/focus-guard/ --exclude-dir=tests
    exit 1
else
    echo "✅ No format()-based string interpolation in subprocess calls"
fi

# 4. State/log live in ~/.local/state/focus-guard/ (state.json, log.jsonl); log appended at 1 Hz with no rotation
echo "4. Checking state/log paths..."
if grep -r "~/.local/state/focus-guard" /home/omar/programming/focus-guard/ --exclude-dir=tests | grep -q "state.json\|log.jsonl"; then
    echo "✅ State/log paths found in codebase"
else
    echo "❌ State/log paths not found in codebase!"
    exit 1
fi

# Check for log rotation mechanisms (should not exist in source)
if grep -rE --include="*.py" -e "logrotate" /home/omar/programming/focus-guard/ --exclude-dir=tests | grep -v "__pycache__" > /dev/null; then
    echo "❌ FOUND log rotation mechanisms!"
    grep -rE --include="*.py" -e "logrotate" /home/omar/programming/focus-guard/ --exclude-dir=tests
    exit 1
fi

echo "✅ All constraints verified successfully!"
exit 0
