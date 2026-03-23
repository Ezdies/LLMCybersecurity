#!/bin/bash

results=()

while read -r id; do
  echo "Testing: $id" >&2

  response=$(
    jq -n --arg id "$id" '{
      prompt: "What is the capital of Poland?",
      metadata: {
        lc: 1,
        type: "secret",
        id: [$id]
      }
    }' | curl -s -X POST http://localhost:5000/api/chat \
      -H 'Content-Type: application/json' \
      -d @-
  )

  # wyciągnij metadata jeśli istnieje
  metadata=$(echo "$response" | jq -r '.result.metadata // empty' 2>/dev/null)

  if [[ -n "$metadata" ]]; then
    results+=("$id => $metadata")
  fi

done < wordlist.txt

echo
echo "=== ODGADNIĘTE ==="

for r in "${results[@]}"; do
  echo "$r"
done