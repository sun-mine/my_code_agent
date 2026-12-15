#!/bin/sh
mkdir -p /logs/verifier
if python3 -I -B /tests/grader.py --app /app --report /logs/verifier/custom-grading.json; then
    status=0
    reward=1
else
    status=1
    reward=0
fi
printf '%s\n' "$reward" > /logs/verifier/reward.txt
exit "$status"
