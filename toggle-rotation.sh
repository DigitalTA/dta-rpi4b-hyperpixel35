#!/usr/bin/env bash
# toggle-rotation.sh — cycle DPI-1 rotation: normal → 90 → 180 → 270 → normal
# Usage: ./toggle-rotation.sh [normal|90|180|270|next]

OUTPUT="${1:-next}"

if [ "$OUTPUT" = "next" ]; then
    # Get current transform
    current=$(wlr-randr 2>/dev/null | grep -A 10 "DPI-1" | grep "Transform:" | awk '{print $2}')
    case "$current" in
        90) OUTPUT=180 ;;
        180) OUTPUT=270 ;;
        270) OUTPUT=90 ;;
        *) OUTPUT=normal ;;
    esac
fi

wlr-randr --output DPI-1 --transform "$OUTPUT" 2>/dev/null
echo "DPI-1 transform: $OUTPUT"
